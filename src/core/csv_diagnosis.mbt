///|
/// One optional downstream table with its own persistent record key.
/// References are ordered to match the primary key, independently of CSV order.
pub(all) struct CsvDependents {
  before : LookupTable
  after : LookupTable
  keys : Array[String]
  references : Array[String]
}

///|
#derive(Eq, Debug, ToJson)
pub(all) struct CsvMissingRecord {
  key : Array[String]
  group : Array[String]
  old_lines : (Int32, Int32)
  reason : String
  affected_keys : Array[Array[String]]
}

///|
#derive(Eq, Debug, ToJson)
pub(all) struct CsvAddedRecord {
  key : Array[String]
  group : Array[String]
  new_lines : (Int32, Int32)
}

///|
#derive(Eq, Debug, ToJson)
pub(all) struct CsvMovedRecord {
  key : Array[String]
  old_group : Array[String]
  new_group : Array[String]
  old_lines : (Int32, Int32)
  new_lines : (Int32, Int32)
}

///|
/// Each row belongs to exactly one class on each side. Unchanged records
/// cancel out. Count ambiguous records separately instead of pairing them.
#derive(Eq, Debug, ToJson)
pub(all) struct CsvGroupBalance {
  group : Array[String]
  old_count : Int32
  new_count : Int32
  mut missing : Int32
  mut added : Int32
  mut moved_out : Int32
  mut moved_in : Int32
  mut conflict_old : Int32
  mut conflict_new : Int32
}

///|
#derive(Eq, Debug, ToJson)
pub(all) struct CsvDiagnosis {
  key_columns : Array[String]
  child_key_columns : Array[String]
  reference_columns : Array[String]
  counts : GroupCountReport
  balances : Array[CsvGroupBalance]
  missing : Array[CsvMissingRecord]
  added : Array[CsvAddedRecord]
  moved : Array[CsvMovedRecord]
  conflicts : Array[CsvKeyConflict]
  impact : ReferenceImpact?
}

///|
/// Count thresholds do not suppress a proven key disappearance.
pub fn CsvDiagnosis::is_clean(self : CsvDiagnosis) -> Bool {
  self.counts.is_clean() &&
  self.missing.is_empty() &&
  self.conflicts.is_empty() &&
  self.impact.map(i => i.is_clean()).unwrap_or(true)
}

///|
fn LookupTable::group_snapshot(
  self : LookupTable,
  groups : Array[String],
) -> Result[GroupCountAccumulator, String] {
  let acc = match
    GroupCountAccumulator::new(self.table.name, self.table.header, groups) {
    Ok(acc) => acc
    Err(e) => return Err(e)
  }
  for i, row in self.table.rows {
    let (start, end) = self.spans[i + 1]
    if acc.feed(row, start_line=start, end_line=end) is Err(e) {
      return Err(e)
    }
  }
  Ok(acc)
}

///|
/// Compare stable identities even when the group count has not changed.
/// Only link a missing parent to an unchanged, previously resolved reference.
/// No business cause or alternate identity is guessed from a similar value.
pub fn diagnose_csv_versions(
  old : LookupTable,
  current : LookupTable,
  keys : Array[String],
  groups : Array[String],
  related? : CsvDependents,
  min_loss~ : Int32 = 1,
  min_percent~ : Int32 = 0,
) -> Result[CsvDiagnosis, String] {
  let prior = match old.group_snapshot(groups) {
    Ok(s) => s
    Err(e) => return Err(e)
  }
  let now = match current.group_snapshot(groups) {
    Ok(s) => s
    Err(e) => return Err(e)
  }
  let counts = match compare_group_counts(prior, now, min_loss~, min_percent~) {
    Ok(c) => c
    Err(e) => return Err(e)
  }
  let before = match CsvSnapshotIndex::new(old, keys) {
    Ok(idx) => idx
    Err(e) => return Err(e)
  }
  let after = match CsvSnapshotIndex::new(current, keys) {
    Ok(idx) => idx
    Err(e) => return Err(e)
  }
  let ledger : Map[Array[String], CsvGroupBalance] = Map([])
  fn balance(group : Array[String]) -> CsvGroupBalance {
    if ledger.get(group) is Some(b) {
      return b
    }
    let b : CsvGroupBalance = {
      group,
      old_count: prior.counts.get(group).unwrap_or(0),
      new_count: now.counts.get(group).unwrap_or(0),
      missing: 0,
      added: 0,
      moved_out: 0,
      moved_in: 0,
      conflict_old: 0,
      conflict_new: 0,
    }
    ledger[group] = b
    b
  }
  fn old_group(i : Int32) -> Array[String] {
    prior.positions.map(col => old.table.rows[i][col])
  }
  fn new_group(i : Int32) -> Array[String] {
    now.positions.map(col => current.table.rows[i][col])
  }
  let missing : Array[CsvMissingRecord] = []
  let added : Array[CsvAddedRecord] = []
  let moved : Array[CsvMovedRecord] = []
  let affected : Map[Array[String], Array[Array[String]]] = Map([])
  let conflicts = visit_csv_keys(before, after, (key, i, j) => {
    match (i, j) {
      (Some(i), None) => {
        let b = balance(old_group(i))
        b.missing += 1
        let reason = if b.new_count == 0 {
          "group_disappeared"
        } else if b.new_count < b.old_count {
          "group_decreased"
        } else {
          "count_offset"
        }
        let affected_keys = []
        if related is Some(_) {
          affected[key] = affected_keys
        }
        missing.push({
          key,
          group: b.group,
          old_lines: before.span(i),
          reason,
          affected_keys,
        })
      }
      (None, Some(j)) => {
        let b = balance(new_group(j))
        b.added += 1
        added.push({ key, group: b.group, new_lines: after.span(j), })
      }
      (Some(i), Some(j)) => {
        let from = old_group(i)
        let dest = new_group(j)
        if from != dest {
          let out = balance(from)
          let incoming = balance(dest)
          out.moved_out += 1
          incoming.moved_in += 1
          moved.push({
            key,
            old_group: from,
            new_group: dest,
            old_lines: before.span(i),
            new_lines: after.span(j),
          })
        }
      }
      (None, None) => ()
    }
  })
  for conflict in conflicts {
    for i in before.by_key.get(conflict.key).unwrap_or([]) {
      let b = balance(old_group(i))
      b.conflict_old += 1
    }
    for j in after.by_key.get(conflict.key).unwrap_or([]) {
      let b = balance(new_group(j))
      b.conflict_new += 1
    }
  }
  let balances = ledger.values().collect()
  balances.sort_by((a, b) => compare_csv_key(a.group, b.group))
  let impact = match related {
    None => None
    Some(child) => {
      if keys.length() != child.references.length() {
        return Err(
          "Select equally many nonempty parent key and foreign key columns",
        )
      }
      let result = match
        reference_impact_indexed(
          before,
          after,
          conflicts,
          child.before,
          child.after,
          child.keys,
          child.references,
        ) {
        Ok(result) => result
        Err(e) => return Err(e)
      }
      for finding in result.findings {
        if finding.reason == "target_removed" &&
          finding.old_reference is Some(parent) &&
          affected.get(parent) is Some(children) {
          children.push(finding.key)
        }
      }
      Some(result)
    }
  }
  Ok({
    key_columns: keys.copy(),
    child_key_columns: related.map(child => child.keys.copy()).unwrap_or([]),
    reference_columns: related
    .map(child => child.references.copy())
    .unwrap_or([]),
    counts,
    balances,
    missing,
    added,
    moved,
    conflicts,
    impact,
  })
}
