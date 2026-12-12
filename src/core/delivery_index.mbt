///|
/// A consistent projection read in a single host transaction. Missing records
/// are authoritative absences. See docs/INDEXED-MONITOR.md for the read set.
#derive(ToJson, @json.FromJson)
pub(all) struct DeliveryProjection {
  sequence : Int32
  head : String
  rows : Array[DeliveryRow]
  links : Array[(Array[String], Array[String])]
  // Empty group denotes a key absent from the accepted baseline.
  originals : Array[(Array[String], Array[String])]
  seen : Array[(String, Array[String], DeliveryPoint)]
}

///|
/// Persist this patch together with the input changes in the same transaction.
#derive(ToJson)
pub(all) struct DeliveryPatch {
  sequence : Int32
  head : String
  reset_originals : Bool
  originals : Array[(Array[String], Array[String])]
  seen : Array[(String, Array[String], DeliveryPoint)]
  report : DeliveryReport
}

///|
#derive(ToJson, @json.FromJson)
priv struct DeliveryHead {
  version : Int32
  sequence : Int32
  policy : DeliveryPolicy
  widths : DeliveryWidths
  point : DeliveryPoint
  sample : VolumeSample
  history : Array[(DeliveryPoint, VolumeSample)]
  active : Array[DeliveryEvidence]
}

///|
fn delivery_head_load(
  m : DeliveryMonitor,
  page : DeliveryProjection,
) -> Result[Int32, String] {
  if page.sequence == 0 {
    if page.head != "" ||
      !page.rows.is_empty() ||
      !page.links.is_empty() ||
      !page.originals.is_empty() ||
      !page.seen.is_empty() {
      return Err("Unexpected initial delivery state")
    }
    return Ok(0)
  }
  let pair : (String, Int32) = @json.from_json(@json.parse(page.head)) catch {
    _ => return Err("Malformed delivery head")
  }
  if delivery_checksum(pair.0) != pair.1 ||
    @json.to_json(pair).stringify() != page.head {
    return Err("Invalid delivery head checksum")
  }
  let head : DeliveryHead = @json.from_json(@json.parse(pair.0)) catch {
    _ => return Err("Malformed delivery state")
  }
  if head.version != 1 ||
    head.sequence != page.sequence ||
    head.policy != m.policy ||
    head.history.length() > head.policy.window ||
    @json.to_json(head).stringify() != pair.0 {
    return Err("Wrong version, sequence or policy in delivery state")
  }
  let w = head.widths
  if w.key < 0 ||
    w.child < 0 ||
    w.group < 0 ||
    w.values < -1 ||
    head.point.period < 0 ||
    head.point.revision < 0 {
    return Err("Invalid delivery state dimensions")
  }
  let mut last = -1
  for item in head.history {
    if item.0.period <= last ||
      item.0.period >= head.point.period ||
      item.0.revision < 0 {
      return Err("Unordered delivery baseline")
    }
    // The current sample may be empty. Match the first group to the stored
    // width here. The count validator checks that all other widths agree.
    if !item.1.partitions.is_empty() &&
      item.1.partitions[0].group.length() != w.group {
      return Err("Invalid group width in head")
    }
    last = item.0.period
    m.history.push(item)
  }
  if review_volumes(head.history.map(h => h.1), head.sample) is Err(_) {
    return Err("Inconsistent delivery counts")
  }
  for p in head.sample.partitions {
    if p.group.length() != w.group {
      return Err("Invalid group width in head")
    }
    m.counts[p.group] = p.count
  }
  for issue in head.active {
    // Open evidence is sorted by kind and fixed-width identity. Never let
    // incompatible restored keys reach the comparator.
    if !(match issue.kind {
        "missing_key" =>
          head.policy.stable_keys &&
          w.key > 0 &&
          w.group > 0 &&
          delivery_width_ok(issue.key, w.key) &&
          delivery_width_ok(issue.group, w.group)
        "broken_reference" =>
          w.child > 0 &&
          w.key > 0 &&
          delivery_width_ok(issue.key, w.child) &&
          delivery_width_ok(issue.target, w.key)
        "volume_drop" =>
          issue.group.is_empty() ||
          (w.group > 0 && delivery_width_ok(issue.group, w.group))
        _ => false
      }) {
      return Err("Invalid active delivery evidence")
    }
    let id = (
      issue.kind,
      if issue.kind == "volume_drop" {
        issue.group
      } else {
        issue.key
      },
    )
    if m.active.contains(id) {
      return Err("Duplicate active evidence")
    }
    m.active[id] = issue
    m.seen[id] = head.point
  }
  if head.active.is_empty() {
    m.candidate = Some(head.sample)
  }
  m.latest = Some(head.point)
  m.widths = w
  let counts = m.counts.copy()
  for row in page.rows {
    if w.key == 0 ||
      !delivery_width_ok(row.key, w.key) ||
      row.values.length() != w.values ||
      m.rows.contains(row.key) ||
      counts.get(row.group).unwrap_or(0) < 1 {
      return Err("Inconsistent indexed row")
    }
    counts[row.group] = counts[row.group] - 1
    m.rows[row.key] = row
  }
  for pair in page.links {
    if w.child == 0 ||
      !delivery_width_ok(pair.0, w.child) ||
      !delivery_width_ok(pair.1, w.key) ||
      m.links.contains(pair.0) {
      return Err("Invalid indexed reference")
    }
    m.replace_link(pair.0, Some(pair.1))
  }
  for pair in page.originals {
    if !delivery_width_ok(pair.0, w.key) ||
      m.original.contains(pair.0) ||
      (!pair.1.is_empty() && !delivery_width_ok(pair.1, w.group)) {
      return Err("Invalid indexed baseline")
    }
    m.original[pair.0] = if pair.1.is_empty() { None } else { Some(pair.1) }
  }
  let read : Map[(String, Array[String]), Bool] = Map([])
  for item in page.seen {
    let id = (item.0, item.1)
    if read.contains(id) ||
      item.2.period < 0 ||
      item.2.revision < 0 ||
      item.2.period > head.point.period ||
      (
        item.2.period == head.point.period &&
        item.2.revision > head.point.revision
      ) ||
      (m.active.contains(id) && item.2 != head.point) {
      return Err("Invalid delivery occurrence")
    }
    read[id] = true
    m.seen[id] = item.2
  }
  Ok(head.sample.total - page.rows.length())
}

///|
/// Stage one indexed change without replaying previous batches. No writes
/// occur here. The host must atomically check sequence and install all outputs.
pub fn DeliveryMonitor::stage_index(
  page : DeliveryProjection,
  batch : DeliveryBatch,
  window~ : Int32 = 7,
  min_history~ : Int32 = 3,
  min_drop~ : Int32 = 1,
  mad_multiplier~ : Int32 = 3,
  stable_keys~ : Bool = true,
) -> Result[DeliveryPatch, String] {
  if page.sequence < 0 || page.sequence == 2147483647 {
    return Err("Invalid index sequence")
  }
  let m = match
    DeliveryMonitor::new(
      window~,
      min_history~,
      min_drop~,
      mad_multiplier~,
      stable_keys~,
    ) {
    Ok(v) => v
    Err(e) => return Err(e)
  }
  let stored_rows = match delivery_head_load(m, page) {
    Ok(n) => n
    Err(e) => return Err(e)
  }
  match m.validate_batch(batch, stored_rows~) {
    Ok(w) => m.widths = w
    Err(e) => return Err(e)
  }
  let reset_originals = m.latest is Some(last) &&
    last.period < batch.period &&
    m.candidate is Some(_)
  let report = m.commit_batch(batch, stored_rows~)
  let active = report.evidence.filter(e => e.transition != "resolved")
  let state : DeliveryHead = {
    version: 1,
    sequence: page.sequence + 1,
    policy: m.policy,
    widths: m.widths,
    point: m.latest.unwrap(),
    sample: report.sample,
    history: m.history,
    active,
  }
  let body = @json.to_json(state).stringify()
  let originals = m.original.iter().map(x => (x.0, x.1.unwrap_or([]))).collect()
  originals.sort_by((a, b) => compare_csv_key(a.0, b.0))
  Ok({
    sequence: state.sequence,
    head: @json.to_json((body, delivery_checksum(body))).stringify(),
    reset_originals,
    originals,
    seen: active.map(e => {
      (
        e.kind,
        if e.kind == "volume_drop" {
          e.group
        } else {
          e.key
        },
        state.point,
      )
    }),
    report,
  })
}
