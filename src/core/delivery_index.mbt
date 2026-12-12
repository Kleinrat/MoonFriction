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
/// The v1 wire format stores every sample in a single JSON string. Let the
/// derived codec handle metadata, serializing partitions and outstanding issues
/// one entry at a time instead of building a full JSON tree for each period.
/// Hash the original UTF-16 units, then escape each batch as part of the
/// same JSON string. Only the enclosing pair contributes outer quotes.
fn DeliveryHead::write(
  head : DeliveryHead,
  emit : (StringView) -> Unit,
) -> Unit {
  fn full() -> Unit {
    let body = @json.to_json(head).stringify()
    emit(@json.to_json((body, delivery_checksum(body))).stringify()[:])
  }
  let samples = [head.sample]
  for pair in head.history {
    samples.push(pair.1)
  }
  if head.active.length() < 256 &&
    samples.iter().all(s => s.partitions.length() < 256) {
    return full()
  }
  let skeleton = {
    ..head,
    active: [],
    sample: { ..head.sample, partitions: [], },
    history: head.history.map(pair => (pair.0, { ..pair.1, partitions: [], })),
  }
  let frame = @json.to_json(skeleton).stringify()
  let marker = ",\"partitions\":["
  // Validate all slots before emitting the first byte. A different
  // derived layout must still fall back to full serialization.
  let offsets = []
  let mut cursor = 0
  for _ in samples {
    guard frame[cursor:].find(marker[:]) is Some(pos) else { return full() }
    cursor += pos + marker.length()
    offsets.push(cursor)
  }
  let issues = ",\"active\":["
  guard frame[cursor:].find(issues[:]) is Some(pos) else { return full() }
  let start = cursor + pos + issues.length()
  let out = StringBuilder()
  let mut hash = 1
  emit("[\"")
  fn flush() -> Unit {
    let part = out.to_string()
    out.reset()
    hash = delivery_checksum(part, initial=hash)
    let quoted = @json.to_json(part).stringify()
    emit(quoted[1:quoted.length() - 1])
  }
  cursor = 0
  for index, sample in samples {
    let start = offsets[index]
    out.write_stringview(frame[cursor:start])
    for i, part in sample.partitions {
      if i > 0 {
        out.write_char(',')
      }
      out.write_string("{\"group\":")
      out.write_string(@json.to_json(part.group).stringify())
      out.write_string(",\"count\":")
      out.write_string(part.count.to_string())
      out.write_char('}')
      if i % 256 == 255 || i + 1 == sample.partitions.length() {
        flush()
      }
    }
    cursor = start
  }
  out.write_stringview(frame[cursor:start])
  for i, issue in head.active {
    if i > 0 {
      out.write_char(',')
    }
    out.write_string(@json.to_json(issue).stringify())
    if i % 256 == 255 {
      flush()
    }
  }
  out.write_stringview(frame[start:])
  flush()
  emit("\",")
  emit(hash.to_string()[:])
  emit("]")
}

///|
fn DeliveryHead::encode(head : DeliveryHead) -> String {
  let output = StringBuilder()
  head.write(chunk => output.write_stringview(chunk))
  output.to_string()
}

///|
/// Match the entire canonical envelope, including escaping, checksum text
/// and final length. A matching chunk ends at a complete character.
fn DeliveryHead::matches(head : DeliveryHead, input : String) -> Bool {
  let mut offset = 0
  let mut ok = true
  head.write(chunk => {
    if ok && input[offset:].has_prefix(chunk) {
      offset += chunk.length()
    } else {
      ok = false
    }
  })
  ok && offset == input.length()
}

///|
/// Read one canonical array in batches. Count braces only outside strings,
/// passing all JSON decoding, including escape handling, to the standard
/// library. The caller always compares the complete re-encoding with input.
fn[T : @json.FromJson] head_read_objects(
  body : String,
  start : Int32,
  parts : Array[T],
) -> Int32 raise {
  let mut quoted = false
  let mut depth = 0
  let mut begin = start
  let mut count = 0
  let mut i = start - 1
  while i + 1 < body.length() {
    i += 1
    let unit = body.code_unit_at(i)
    if quoted {
      if unit == '\\' {
        i += 1
      } else if unit == '"' {
        quoted = false
      }
      continue
    }
    if unit == '"' {
      quoted = true
    } else if unit == '{' {
      depth += 1
    } else if unit == '}' {
      if depth == 0 {
        fail("Unexpected object delimiter")
      }
      depth -= 1
      if depth == 0 {
        count += 1
      }
    } else if depth == 0 && (unit == ']' || (unit == ',' && count == 256)) {
      if begin < i {
        let chunk = "[" + body[begin:i].to_owned() + "]"
        let values : Array[T] = @json.from_json(@json.parse(chunk))
        parts.append(values[:])
      }
      if unit == ']' {
        return i
      }
      begin = i + 1
      count = 0
    }
  }
  fail("Unterminated delivery records")
}

///|
fn decode_delivery_head(body : String) -> DeliveryHead raise {
  if body.length() < 32768 {
    return @json.from_json(@json.parse(body))
  }
  let reduced = StringBuilder()
  let arrays : Array[Array[ManifestPartition]] = []
  // This exact token never occurs inside a valid JSON string: quotes there
  // must be escaped. There is one sample and at most 64 historical samples.
  let marker = ",\"partitions\":["
  let mut cursor = 0
  while body[cursor:].find(marker[:]) is Some(pos) {
    if arrays.length() >= 65 {
      fail("Too many delivery samples")
    }
    let start = cursor + pos + marker.length()
    reduced.write_stringview(body[cursor:start])
    let parts = []
    cursor = head_read_objects(body, start, parts)
    arrays.push(parts)
  }
  let issues = ",\"active\":["
  guard body[cursor:].find(issues[:]) is Some(pos) else {
    fail("Missing delivery issues")
  }
  let start = cursor + pos + issues.length()
  reduced.write_stringview(body[cursor:start])
  let active : Array[DeliveryEvidence] = []
  let finish = head_read_objects(body, start, active)
  reduced.write_stringview(body[finish:])
  let head : DeliveryHead = @json.from_json(@json.parse(reduced.to_string()))
  if arrays.length() != head.history.length() + 1 {
    fail("Missing delivery samples")
  }
  {
    ..head,
    active,
    sample: { ..head.sample, partitions: arrays[0], },
    history: head.history.mapi((i, pair) => {
      (pair.0, { ..pair.1, partitions: arrays[i + 1], })
    }),
  }
}

///|
fn indexed_point_ok(point : DeliveryPoint, last : DeliveryPoint) -> Bool {
  point.period >= 0 &&
  point.revision >= 0 &&
  (
    point.period < last.period ||
    (point.period == last.period && point.revision <= last.revision)
  )
}

///|
/// Use the same identity rules for the open issues in the head and for
/// persisted occurrences, including those that have since been resolved.
fn indexed_identity_ok(
  kind : String,
  id : Array[String],
  head : DeliveryHead,
) -> Bool {
  let w = head.widths
  match kind {
    "missing_key" =>
      head.policy.stable_keys &&
      !head.history.is_empty() &&
      w.group > 0 &&
      delivery_width_ok(id, w.key)
    "broken_reference" => w.child > 0 && delivery_width_ok(id, w.child)
    "volume_drop" =>
      head.history.length() >= head.policy.min_history &&
      w.group > 0 &&
      (id.is_empty() || delivery_width_ok(id, w.group))
    _ => false
  }
}

///|
fn indexed_evidence_ok(issue : DeliveryEvidence, head : DeliveryHead) -> Bool {
  if !indexed_point_ok(issue.first_seen, head.point) ||
    (issue.previous is Some(prev) && !indexed_point_ok(prev, head.point)) {
    return false
  }
  let w = head.widths
  match issue.kind {
    "missing_key" =>
      delivery_width_ok(issue.group, w.group) &&
      issue.target.is_empty() &&
      issue.volume is None
    "broken_reference" =>
      delivery_width_ok(issue.target, w.key) &&
      issue.group.is_empty() &&
      issue.volume is None
    "volume_drop" =>
      issue.key.is_empty() &&
      issue.target.is_empty() &&
      issue.volume is Some(v) &&
      v.alert &&
      v.group == issue.group
    _ => false
  }
}

///|
/// Count only known before images. Unloaded rows may account for the rest.
/// Missing keys are already in the head, so count them once even when their
/// original groups are also projected.
fn indexed_originals_ok(m : DeliveryMonitor, head : DeliveryHead) -> Bool {
  if !head.policy.stable_keys || head.history.is_empty() {
    return m.original.is_empty()
  }
  let baseline = head.history[head.history.length() - 1].1
  let required : Map[Array[String], Int32] = Map([])
  let mut retained = baseline.total
  for issue in head.active {
    if issue.kind == "missing_key" {
      retained -= 1
      required[issue.group] = required.get(issue.group).unwrap_or(0) + 1
    }
  }
  if retained < 0 || retained > head.sample.total {
    return false
  }
  let mut available = head.sample.total - retained
  for key, original in m.original {
    if m.active.get(("missing_key", key)) is Some(issue) {
      if original != Some(issue.group) {
        return false
      }
    } else if original is Some(group) {
      required[group] = required.get(group).unwrap_or(0) + 1
    } else if m.rows.contains(key) {
      // Present today but absent from the baseline.
      if available == 0 {
        return false
      }
      available -= 1
    }
  }
  if !required.is_empty() {
    for part in baseline.partitions {
      if required.get(part.group).unwrap_or(0) > part.count {
        return false
      }
      required.remove(part.group)
    }
  }
  required.is_empty()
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
  if delivery_checksum(pair.0) != pair.1 {
    return Err("Invalid delivery head checksum")
  }
  // On rejection retain the original distinction between a noncanonical
  // envelope and a malformed body. Valid heads need only the streamed check.
  fn invalid(message : String) -> Result[Int32, String] {
    if @json.to_json(pair).stringify() != page.head {
      Err("Invalid delivery head checksum")
    } else {
      Err(message)
    }
  }
  let head : DeliveryHead = decode_delivery_head(pair.0) catch {
    _ => return invalid("Malformed delivery state")
  }
  if head.version != 1 ||
    head.sequence != page.sequence ||
    head.policy != m.policy ||
    head.history.length() > head.policy.window ||
    !head.matches(page.head) {
    return invalid("Wrong version, sequence or policy in delivery state")
  }
  let w = head.widths
  if w.key < 0 ||
    w.child < 0 ||
    w.group < 0 ||
    w.values < -1 ||
    (w.group == 0) != (w.values == -1) ||
    (w.key == 0 && (w.group > 0 || w.child > 0)) ||
    head.point.period < 0 ||
    head.point.revision < 0 ||
    head.point.revision >= head.sequence {
    return Err("Invalid delivery state dimensions")
  }
  // Each retained period and the current one consumed revision + 1
  // commits. Only the remaining commits can belong to other periods.
  let mut remaining = head.sequence - head.point.revision - 1
  let accepted : Map[Int32, Int32] = Map([])
  let mut last = -1
  for item in head.history {
    if item.0.period <= last ||
      item.0.period >= head.point.period ||
      item.0.revision < 0 ||
      item.0.revision >= remaining {
      return Err("Unordered delivery baseline")
    }
    // Validate all retained samples, including when the current one is empty.
    // Scores are only needed after applying the incoming batch.
    if !item.1.partitions.is_empty() &&
      item.1.partitions[0].group.length() != w.group {
      return Err("Invalid group width in head")
    }
    if volume_partitions(item.1, w.group) is Err(_) {
      return Err("Inconsistent delivery counts")
    }
    last = item.0.period
    accepted[last] = item.0.revision
    remaining -= item.0.revision + 1
    m.history.push(item)
  }
  if volume_partitions(head.sample, w.group) is Err(_) {
    return Err("Inconsistent delivery counts")
  }
  for p in head.sample.partitions {
    m.counts[p.group] = p.count
  }
  for issue in head.active {
    let id = (
      issue.kind,
      if issue.kind == "volume_drop" {
        issue.group
      } else {
        issue.key
      },
    )
    if !indexed_identity_ok(id.0, id.1, head) ||
      !indexed_evidence_ok(issue, head) {
      return Err("Invalid active delivery evidence")
    }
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
  // The provisional monitor is private. Consume its counts while checking
  // row multiplicity, then restore them before evaluating the batch.
  for row in page.rows {
    if w.key == 0 ||
      !delivery_width_ok(row.key, w.key) ||
      row.values.length() != w.values ||
      m.rows.contains(row.key) ||
      m.active.contains(("missing_key", row.key)) ||
      m.counts.get(row.group).unwrap_or(0) < 1 {
      return Err("Inconsistent indexed row")
    }
    m.counts[row.group] = m.counts[row.group] - 1
    m.rows[row.key] = row
  }
  for row in page.rows {
    m.counts[row.group] = m.counts[row.group] + 1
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
  for issue in head.active {
    if issue.kind == "broken_reference" {
      let target = m.links.get(issue.key)
      if issue.transition == "unverified" {
        if target is Some(_) {
          return Err("Invalid indexed reference")
        }
      } else if m.rows.contains(issue.target) ||
        (target is Some(key) && key != issue.target) {
        return Err("Invalid indexed reference")
      }
    }
  }
  for pair in page.originals {
    if w.key == 0 ||
      w.group == 0 ||
      !delivery_width_ok(pair.0, w.key) ||
      m.original.contains(pair.0) ||
      (!pair.1.is_empty() && !delivery_width_ok(pair.1, w.group)) {
      return Err("Invalid indexed baseline")
    }
    m.original[pair.0] = if pair.1.is_empty() { None } else { Some(pair.1) }
  }
  if !indexed_originals_ok(m, head) {
    return Err("Invalid indexed baseline")
  }
  let read : Map[(String, Array[String]), Bool] = Map([])
  for item in page.seen {
    let id = (item.0, item.1)
    // A final accepted revision had no open issues. Earlier revisions
    // in that same period may have raised and then resolved an issue.
    if read.contains(id) ||
      !indexed_identity_ok(id.0, id.1, head) ||
      !indexed_point_ok(item.2, head.point) ||
      (
        item.2.period < head.point.period &&
        item.2.revision >= accepted.get(item.2.period).unwrap_or(remaining)
      ) ||
      m.active.contains(id) != (item.2 == head.point) {
      return Err("Invalid delivery occurrence")
    }
    // Until the window fills, every accepted period is still visible.
    // Missing keys require one earlier baseline and drops need min_history.
    if head.history.length() < head.policy.window {
      let needed = match item.0 {
        "missing_key" => 1
        "volume_drop" => head.policy.min_history
        _ => 0
      }
      if needed > 0 && item.2.period <= head.history[needed - 1].0.period {
        return Err("Invalid delivery occurrence")
      }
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
  let originals = m.original.iter().map(x => (x.0, x.1.unwrap_or([]))).collect()
  originals.sort_by((a, b) => compare_csv_key(a.0, b.0))
  let encoded = state.encode()
  Ok({
    sequence: state.sequence,
    head: encoded,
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
