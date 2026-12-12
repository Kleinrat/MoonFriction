///|
/// Counts from earlier accepted snapshots, in chronological order. The caller
/// chooses comparable periods (for example, only Mondays) before calling.
#derive(ToJson, @json.FromJson)
pub(all) struct VolumeSample {
  total : Int32
  partitions : Array[ManifestPartition]
}

///|
#derive(ToJson, Eq, Debug, @json.FromJson)
pub(all) struct VolumeFinding {
  group : Array[String]
  observed : Int32
  median : Double
  mad : Double
  drop : Double
  alert : Bool
}

///|
#derive(ToJson)
pub(all) struct VolumeReview {
  ready : Bool
  history_size : Int32
  total : VolumeFinding?
  drops : Array[VolumeFinding]
}

///|
fn volume_median(values : Array[Double]) -> Double {
  values.sort()
  let n = values.length()
  (values[(n - 1) / 2] + values[n / 2]) / 2.0
}

///|
fn volume_score(
  group : Array[String],
  old : Array[Double],
  observed : Int32,
  min_drop : Int32,
  mad_multiplier : Int32,
) -> VolumeFinding {
  let median = volume_median(old)
  // old is private scratch. Its original order is already lost to the median.
  for i in 0..<old.length() {
    old[i] = (old[i] - median).abs()
  }
  let mad = volume_median(old)
  let drop = median - observed.to_double()
  {
    group,
    observed,
    median,
    mad,
    drop,
    alert: drop >= min_drop.to_double() &&
    drop > mad_multiplier.to_double() * mad,
  }
}

///|
/// Evaluate one complete comparable window at a time. The caller supplies
/// zeroes for dates where this partition is absent, in chronological order.
/// At most 64 counts are materialized regardless of the number of groups.
pub fn review_volume_window(
  previous : Array[Int32],
  observed : Int32,
  min_drop~ : Int32 = 1,
  mad_multiplier~ : Int32 = 3,
) -> Result[VolumeFinding, String] {
  if previous.length() < 2 ||
    previous.length() > 64 ||
    min_drop < 1 ||
    mad_multiplier < 0 ||
    mad_multiplier > 100 ||
    observed < 0 ||
    previous.iter().any(n => n < 0) {
    return Err("Invalid volume window")
  }
  Ok(
    volume_score(
      [],
      previous.map(n => n.to_double()),
      observed,
      min_drop,
      mad_multiplier,
    ),
  )
}

///|
/// Borrow ordered samples. Sort a shallow copy only for public callers that
/// supply out-of-order groups. Validate width before comparing any keys.
fn volume_partitions(
  sample : VolumeSample,
  width : Int32,
) -> Result[Array[ManifestPartition], String] {
  let parts = sample.partitions
  let mut remaining = sample.total
  if remaining < 0 {
    return Err("Negative sample total")
  }
  let mut ordered = true
  for i, part in parts {
    if width == 0 ||
      width != part.group.length() ||
      part.group.contains("") ||
      part.count < 1 ||
      part.count > remaining {
      return Err("Invalid volume partition")
    }
    if i > 0 && ordered {
      let order = compare_csv_key(parts[i - 1].group, part.group)
      if order == 0 {
        return Err("Invalid volume partition")
      }
      ordered = order < 0
    }
    remaining -= part.count
  }
  let sorted = if ordered {
    parts
  } else {
    let copy = parts.copy()
    copy.sort_by((a, b) => compare_csv_key(a.group, b.group))
    for i in 1..<copy.length() {
      if copy[i - 1].group == copy[i].group {
        return Err("Invalid volume partition")
      }
    }
    copy
  }
  if remaining != 0 {
    return Err("Partition counts must sum to the sample total")
  }
  Ok(sorted)
}

///|
/// Merge the per-period runs with one cursor each. Advance all equal keys
/// in the same step. Absent groups contribute zero, including the current day.
fn volume_drops(
  runs : Array[Array[ManifestPartition]],
  min_drop : Int32,
  mad_multiplier : Int32,
) -> Array[VolumeFinding] {
  let last = runs.length() - 1
  let cursors = FixedArray::make(runs.length(), 0)
  let scratch = Array::make(last, 0.0)
  let drops = []
  while true {
    let mut first = -1
    for i, run in runs {
      if cursors[i] < run.length() &&
        (
          first < 0 ||
          compare_csv_key(
            run[cursors[i]].group,
            runs[first][cursors[first]].group,
          ) <
          0
        ) {
        first = i
      }
    }
    if first < 0 {
      break
    }
    let key = runs[first][cursors[first]].group
    let mut observed = 0
    for i, run in runs {
      let c = cursors[i]
      let value = if c < run.length() && run[c].group == key {
        cursors[i] += 1
        run[c].count
      } else {
        0
      }
      if i == last {
        observed = value
      } else {
        scratch[i] = value.to_double()
      }
    }
    let finding = volume_score(key, scratch, observed, min_drop, mad_multiplier)
    if finding.alert {
      drops.push(finding)
    }
  }
  drops
}

///|
/// A downward change must meet the minimum absolute loss and strictly exceed
/// the configured multiple of the median absolute deviation. Never divide by
/// MAD: a perfectly flat past is a common, valid input.
pub fn review_volumes(
  previous : Array[VolumeSample],
  current : VolumeSample,
  min_history~ : Int32 = 3,
  min_drop~ : Int32 = 1,
  mad_multiplier~ : Int32 = 3,
) -> Result[VolumeReview, String] {
  if min_history < 2 ||
    min_history > 64 ||
    previous.length() > 64 ||
    min_drop < 1 ||
    mad_multiplier < 0 ||
    mad_multiplier > 100 {
    return Err("Invalid volume history or thresholds")
  }
  let mut width = 0
  let runs = []
  for i in 0..<=previous.length() {
    let sample = if i == previous.length() { current } else { previous[i] }
    if width == 0 && !sample.partitions.is_empty() {
      width = sample.partitions[0].group.length()
    }
    match volume_partitions(sample, width) {
      Ok(parts) => runs.push(parts)
      Err(reason) => return Err(reason)
    }
  }
  let history_size = previous.length()
  if history_size < min_history {
    return Ok({ ready: false, history_size, total: None, drops: [], })
  }
  let total = volume_score(
    [],
    previous.map(s => s.total.to_double()),
    current.total,
    min_drop,
    mad_multiplier,
  )
  let drops = volume_drops(runs, min_drop, mad_multiplier)
  Ok({ ready: true, history_size, total: Some(total), drops, })
}

///|
#derive(ToJson)
pub(all) struct CsvMonitorStep {
  sample : VolumeSample
  volume : VolumeReview
  missing : Array[CsvMissingRecord]
  missing_sequences : Array[ManifestSequence]
  unverified : Array[UnverifiedReference]
  trace : CsvTraceReport
}

///|
/// Compare a delivery with its most recent accepted peer. Set stable_keys=false
/// for transaction feeds where changing identities alone are not an incident.
/// Identity conflicts and unresolved references remain visible in both modes.
pub fn monitor_csv_step(
  tables : Array[TraceTableInput],
  relationships : Array[TraceRelationship],
  groups : Array[String],
  previous : Array[VolumeSample],
  stable_keys~ : Bool = true,
  watch~ : Array[ReferenceWatch] = [],
  min_history~ : Int32 = 3,
  min_drop~ : Int32 = 1,
  mad_multiplier~ : Int32 = 3,
) -> Result[CsvMonitorStep, String] {
  match
    inspect_csv_delivery(
      tables,
      relationships,
      groups,
      previous,
      stable_keys~,
      watch~,
      min_history~,
      min_drop~,
      mad_multiplier~,
    ) {
    Ok(detail) => Ok(detail.step)
    Err(e) => Err(e)
  }
}

///|
/// Additional counts from the same identity comparison as the original step.
/// Only comparable, unique primary keys are eligible for a confirmed move.
pub(all) struct CsvDeliveryEvidence {
  stable_keys : Bool
  step : CsvMonitorStep
  moved_keys : Int32
  all_keys_missing_groups : Int32
}

///|
/// Preserve monitor_csv_step's result layout for existing consumers.
pub fn inspect_csv_delivery(
  tables : Array[TraceTableInput],
  relationships : Array[TraceRelationship],
  groups : Array[String],
  previous : Array[VolumeSample],
  stable_keys~ : Bool = true,
  watch~ : Array[ReferenceWatch] = [],
  min_history~ : Int32 = 3,
  min_drop~ : Int32 = 1,
  mad_multiplier~ : Int32 = 3,
) -> Result[CsvDeliveryEvidence, String] {
  if tables.is_empty() {
    return Err("Expected a primary table")
  }
  let trace = match trace_csv_dependencies(tables, relationships) {
    Ok(value) => value
    Err(e) => return Err(e)
  }
  let main = tables[0]
  let counts = match main.after.group_snapshot(groups) {
    Ok(value) => value
    Err(e) => return Err(e)
  }
  let partitions : Array[ManifestPartition] = counts.counts
    .iter()
    .map(pair => { group: pair.0, count: pair.1, })
    .collect()
  partitions.sort_by((a, b) => compare_csv_key(a.group, b.group))
  let sample : VolumeSample = { total: counts.rows, partitions, }
  let volume = match
    review_volumes(previous, sample, min_history~, min_drop~, mad_multiplier~) {
    Ok(value) => value
    Err(e) => return Err(e)
  }
  let mut moved_keys = 0
  let mut all_keys_missing_groups = 0
  let missing = if stable_keys {
    let diagnosis = match
      diagnose_csv_versions(main.before, main.after, main.keys, groups) {
      Ok(value) => value
      Err(e) => return Err(e)
    }
    moved_keys = diagnosis.moved.length()
    for b in diagnosis.balances {
      if b.old_count > 0 && b.new_count == 0 && b.missing == b.old_count {
        all_keys_missing_groups += 1
      }
    }
    diagnosis.missing
  } else {
    []
  }
  let missing_sequences = manifest_sequences(
    missing.map(r => {
      key: r.key,
      group: r.group,
      lines: r.old_lines,
      value_sha256: "",
    }),
  )
  let unverified = match recheck_references(tables, relationships, watch) {
    Ok(x) => x
    Err(e) => return Err(e)
  }
  Ok({
    stable_keys,
    step: { sample, volume, missing, missing_sequences, trace, unverified, },
    moved_keys,
    all_keys_missing_groups,
  })
}

///|
pub fn CsvMonitorStep::is_clean(self : CsvMonitorStep) -> Bool {
  self.unverified.is_empty() &&
  self.trace.is_clean() &&
  self.missing.is_empty() &&
  self.volume.drops.is_empty() &&
  !self.volume.total.map(t => t.alert).unwrap_or(false)
}

///|
/// Never infer recovery from the absence of a finding. An empty reference,
/// deletion or duplicate child may have made the comparison inconclusive.
#derive(ToJson, @json.FromJson)
pub(all) struct ReferenceWatch {
  relationship : Int32
  key : Array[String]
}

///|
#derive(ToJson)
pub(all) struct UnverifiedReference {
  watch : ReferenceWatch
  reason : String
}

///|
fn recheck_references(
  tables : Array[TraceTableInput],
  edges : Array[TraceRelationship],
  pending : Array[ReferenceWatch],
) -> Result[Array[UnverifiedReference], String] {
  let unresolved = []
  let table_map : Map[String, TraceTableInput] = Map([])
  for table in tables {
    table_map[table.name] = table
  }
  let index : Map[String, CsvSnapshotIndex] = Map([])
  let refs : Map[Int32, Array[Int32]] = Map([])
  for watch in pending {
    if watch.relationship < 0 || watch.relationship >= edges.length() {
      return Err("Unknown monitored relationship")
    }
    let edge = edges[watch.relationship]
    for name in [edge.parent, edge.child] {
      if !index.contains(name) {
        guard table_map.get(name) is Some(t) else {
          return Err("Unknown monitored table")
        }
        match CsvSnapshotIndex::new(t.after, t.keys) {
          Err(e) => return Err(e)
          Ok(x) => index[name] = x
        }
      }
    }
    let child = index[edge.child]
    if !refs.contains(watch.relationship) {
      match child.input.positions(edge.references) {
        Err(e) => return Err(e)
        Ok(x) => refs[watch.relationship] = x
      }
    }
    let reason = match child.by_key.get(watch.key) {
      None => "child_absent"
      Some([i]) => {
        let target = refs[watch.relationship].map(j => {
          child.input.table.rows[i][j]
        })
        index[edge.parent].resolve_reference(Some(target)).label()
      }
      Some(_) => "duplicate_child"
    }
    if reason != "matched" {
      unresolved.push({ watch, reason, })
    }
  }
  Ok(unresolved)
}
