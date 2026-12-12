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
  let mad = volume_median(old.map(n => (n - median).abs()))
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
  let groups : Map[Array[String], Bool] = Map([])
  let mut width = 0
  let samples = previous.copy()
  samples.push(current)
  let indexes : Array[Map[Array[String], Int32]] = []
  for sample in samples {
    let counts : Map[Array[String], Int32] = Map([])
    let mut rest = sample.total
    if rest < 0 {
      return Err("Negative sample total")
    }
    for part in sample.partitions {
      if width == 0 {
        width = part.group.length()
      }
      if width == 0 ||
        width != part.group.length() ||
        part.group.contains("") ||
        counts.contains(part.group) ||
        part.count < 1 ||
        part.count > rest {
        return Err("Invalid volume partition")
      }
      counts[part.group] = part.count
      groups[part.group] = true
      rest -= part.count
    }
    if rest != 0 {
      return Err("Partition counts must sum to the sample total")
    }
    indexes.push(counts)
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
  let drops = []
  let latest = indexes.pop().unwrap()
  for group, _ in groups {
    let old = indexes.map(m => m.get(group).unwrap_or(0).to_double())
    let result = volume_score(
      group,
      old,
      latest.get(group).unwrap_or(0),
      min_drop,
      mad_multiplier,
    )
    if result.alert {
      drops.push(result)
    }
  }
  drops.sort_by((a, b) => compare_csv_key(a.group, b.group))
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
