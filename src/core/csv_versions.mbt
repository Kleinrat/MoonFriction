///|
#derive(ToJson, Eq, Debug)
pub(all) struct CsvSnapshotRow {
  key : Array[String]
  lines : (Int32, Int32)
  values : Map[String, String]
}

///|
#derive(ToJson, Eq, Debug)
pub(all) struct CsvFieldChange {
  field : String
  before : String
  after : String
}

///|
#derive(ToJson, Eq, Debug)
pub(all) struct CsvChangedRow {
  key : Array[String]
  old_lines : (Int32, Int32)
  new_lines : (Int32, Int32)
  fields : Array[CsvFieldChange]
}

///|
#derive(ToJson, Eq, Debug)
pub(all) struct CsvKeyConflict {
  key : Array[String]
  reason : String
  old_lines : Array[(Int32, Int32)]
  new_lines : Array[(Int32, Int32)]
}

///|
#derive(ToJson, Eq, Debug)
pub(all) struct CsvVersionDiff {
  old_rows : Int32
  new_rows : Int32
  columns_added : Array[String]
  columns_removed : Array[String]
  added : Array[CsvSnapshotRow]
  removed : Array[CsvSnapshotRow]
  changed : Array[CsvChangedRow]
  unchanged : Int32
  conflicts : Array[CsvKeyConflict]
}

///|
priv struct CsvSnapshotIndex {
  input : LookupTable
  by_key : Map[Array[String], Array[Int32]]
}

///|
fn CsvSnapshotIndex::new(
  table : LookupTable,
  columns : Array[String],
) -> Result[CsvSnapshotIndex, String] {
  if columns.is_empty() {
    return Err(table.table.name + ": select at least one key column")
  }
  let positions = match table.positions(columns) {
    Ok(p) => p
    Err(e) => return Err(e)
  }
  let by_key : Map[Array[String], Array[Int32]] = Map([])
  let cursor = LookupCursor::new(table.table.rows)
  let last = last_position(positions)
  for i in 0..<table.table.rows.length() {
    let key = cursor.project(i, positions, last)
    match by_key.get(key) {
      Some(group) => group.push(i)
      None => by_key[key] = [i]
    }
  }
  Ok({ input: table, by_key, })
}

///|
fn CsvSnapshotIndex::span(self : CsvSnapshotIndex, i : Int32) -> (Int32, Int32) {
  self.input.spans[i + 1]
}

///|
fn LookupTable::describe_row(
  self : LookupTable,
  key : Array[String],
  i : Int32,
  cursor : LookupCursor,
) -> CsvSnapshotRow {
  cursor.seek(i)
  let values : Map[String, String] = Map([])
  for j, field in self.table.header {
    values[field] = cursor.value(j)
  }
  { key, lines: self.spans[i + 1], values, }
}

///|
/// Compare two textual keys of the same arity without joining their components.
fn compare_csv_key(a : Array[String], b : Array[String]) -> Int32 {
  for i in 0..<a.length() {
    let order = a[i].lexical_compare(b[i])
    if order != 0 {
      return order
    }
  }
  0
}

///|
/// Visit aligned keys in component-wise lexical order, independent of CSV or map order.
/// Refuse to pair a duplicate on either side, even when the other side is unique.
fn visit_csv_keys(
  old : CsvSnapshotIndex,
  current : CsvSnapshotIndex,
  visit : (Array[String], Int32?, Int32?) -> Unit,
) -> Array[CsvKeyConflict] {
  let keys = old.by_key.keys().collect()
  for key in current.by_key.keys() {
    if !old.by_key.contains(key) {
      keys.push(key)
    }
  }
  keys.sort_by(compare_csv_key)
  let conflicts = []
  for key in keys {
    let before = old.by_key.get(key).unwrap_or([])
    let after = current.by_key.get(key).unwrap_or([])
    if key.contains("") || before.length() > 1 || after.length() > 1 {
      conflicts.push({
        key,
        reason: if key.contains("") {
          "empty_key"
        } else {
          "duplicate_key"
        },
        old_lines: before.map(i => old.span(i)),
        new_lines: after.map(i => current.span(i)),
      })
    } else {
      visit(key, before.get(0), after.get(0))
    }
  }
  conflicts
}

///|
/// For a version diff we only need the first row on each side until a key
/// repeats. Row indices are zero-based, with -1 marking an absent side.
priv struct CsvDiffPair {
  mut before : Int32
  mut after : Int32
  mut repeats : (Array[Int32], Array[Int32])?
}

///|
fn CsvDiffPair::new() -> CsvDiffPair {
  { before: -1, after: -1, repeats: None, }
}

///|
fn CsvDiffPair::extra_rows(self : CsvDiffPair) -> (Array[Int32], Array[Int32]) {
  match self.repeats {
    Some(rows) => rows
    None => {
      let rows = ([], [])
      self.repeats = Some(rows)
      rows
    }
  }
}

///|
/// Preserve the original order and full physical spans on each side, including
/// a unique counterpart of a duplicate or an empty key.
fn diff_spans(
  table : LookupTable,
  first : Int32,
  rest : Array[Int32],
) -> Array[(Int32, Int32)] {
  if first < 0 {
    return []
  }
  let spans = [table.spans[first + 1]]
  for row in rest {
    spans.push(table.spans[row + 1])
  }
  spans
}

///|
/// A single union index lets the two snapshots share a key. Single-column
/// keys borrow the original cell. Composite keys retain exact tuple equality.
fn[K : Eq + Hash] visit_diff_pairs(
  old : LookupTable,
  current : LookupTable,
  old_key : (Int32) -> K,
  new_key : (Int32) -> K,
  to_tuple : (K) -> Array[String],
  visit : (Array[String], Int32?, Int32?) -> Unit,
) -> Array[CsvKeyConflict] {
  let pairs : Map[K, CsvDiffPair] = Map([])
  for i in 0..<old.table.rows.length() {
    let pair = pairs.get_or_init(old_key(i), CsvDiffPair::new)
    if pair.before < 0 {
      pair.before = i
    } else {
      pair.extra_rows().0.push(i)
    }
  }
  for j in 0..<current.table.rows.length() {
    let pair = pairs.get_or_init(new_key(j), CsvDiffPair::new)
    if pair.after < 0 {
      pair.after = j
    } else {
      pair.extra_rows().1.push(j)
    }
  }
  let conflicts = []
  for k, pair in pairs {
    let key = to_tuple(k)
    let empty = key.contains("")
    if empty || pair.repeats is Some(_) {
      let (left, right) = pair.repeats.unwrap_or(([], []))
      conflicts.push({
        key,
        reason: if empty {
          "empty_key"
        } else {
          "duplicate_key"
        },
        old_lines: diff_spans(old, pair.before, left),
        new_lines: diff_spans(current, pair.after, right),
      })
    } else {
      visit(
        key,
        if pair.before < 0 {
          None
        } else {
          Some(pair.before)
        },
        if pair.after < 0 {
          None
        } else {
          Some(pair.after)
        },
      )
    }
  }
  conflicts
}

///|
/// With equal headers an exact record match proves equality. Different raw
/// representations (including optional quoting) still need decoded comparison.
fn same_lookup_record(
  a : LookupSource,
  i : Int32,
  b : LookupSource,
  j : Int32,
) -> Bool {
  a.text[a.start(i):a.ends[i + 1]] == b.text[b.start(j):b.ends[j + 1]]
}

///|
/// Compare two UTF-8 CSV snapshots by exact textual key components. Non-key cells
/// are aligned by column name. Added and removed columns are reported separately.
pub fn compare_csv_versions(
  old : LookupTable,
  current : LookupTable,
  keys : Array[String],
) -> Result[CsvVersionDiff, String] {
  if keys.is_empty() {
    return Err(old.table.name + ": select at least one key column")
  }
  let before = match old.positions(keys) {
    Ok(index) => index
    Err(e) => return Err(e)
  }
  let after = match current.positions(keys) {
    Ok(index) => index
    Err(e) => return Err(e)
  }
  let old_header = old.table.header
  let new_header = current.table.header
  let new_positions : Map[String, Int32] = Map([])
  for i, name in new_header {
    new_positions[name] = i
  }
  let old_names = @hashset.HashSet::from_iter(old_header.iter())
  let columns_added = new_header.filter(name => !old_names.contains(name))
  let columns_removed = old_header.filter(name => !new_positions.contains(name))
  let common : Array[(String, Int32, Int32)] = []
  for i, name in old_header {
    if new_positions.get(name) is Some(j) && !keys.contains(name) {
      common.push((name, i, j))
    }
  }
  common.sort_by((a, b) => a.0.lexical_compare(b.0))
  columns_added.sort_by((a, b) => a.lexical_compare(b))
  columns_removed.sort_by((a, b) => a.lexical_compare(b))
  let added = []
  let removed = []
  let changed = []
  let mut unchanged = 0
  let a = old.table.rows
  let b = current.table.rows
  let left_reader = LookupCursor::new(a)
  let right_reader = LookupCursor::new(b)
  let same_layout = old_header == new_header
  fn visit(key : Array[String], i : Int32?, j : Int32?) -> Unit {
    match (i, j) {
      (Some(i), Some(j)) => {
        if same_layout &&
          a.source is Some(x) &&
          b.source is Some(y) &&
          same_lookup_record(x, i, y, j) {
          unchanged += 1
          return
        }
        left_reader.seek(i)
        right_reader.seek(j)
        let fields = []
        for (name, col1, col2) in common {
          if a.source is Some(x) &&
            b.source is Some(y) &&
            left_reader.raw(x, col1) == right_reader.raw(y, col2) {
            continue
          }
          let left = left_reader.value(col1)
          let right = right_reader.value(col2)
          if left != right {
            fields.push({ field: name, before: left, after: right, })
          }
        }
        if fields.is_empty() {
          unchanged += 1
        } else {
          changed.push({
            key,
            old_lines: old.spans[i + 1],
            new_lines: current.spans[j + 1],
            fields,
          })
        }
      }
      (Some(i), None) => removed.push(old.describe_row(key, i, left_reader))
      (None, Some(j)) => added.push(current.describe_row(key, j, right_reader))
      (None, None) => ()
    }
  }
  let conflicts = if keys.length() == 1 {
    visit_diff_pairs(
      old,
      current,
      i => {
        left_reader.seek(i, through=before[0])
        left_reader.value(before[0])
      },
      j => {
        right_reader.seek(j, through=after[0])
        right_reader.value(after[0])
      },
      k => [k],
      visit,
    )
  } else {
    let last_old = last_position(before)
    let last_new = last_position(after)
    visit_diff_pairs(
      old,
      current,
      i => left_reader.project(i, before, last_old),
      j => right_reader.project(j, after, last_new),
      k => k,
      visit,
    )
  }
  // Only reported rows need ordering. Unchanged keys contribute just a count.
  added.sort_by((a, b) => compare_csv_key(a.key, b.key))
  removed.sort_by((a, b) => compare_csv_key(a.key, b.key))
  changed.sort_by((a, b) => compare_csv_key(a.key, b.key))
  conflicts.sort_by((a, b) => compare_csv_key(a.key, b.key))
  Ok({
    old_rows: old.table.rows.length(),
    new_rows: current.table.rows.length(),
    columns_added,
    columns_removed,
    added,
    removed,
    changed,
    unchanged,
    conflicts,
  })
}

///|
pub fn CsvVersionDiff::is_clean(self : CsvVersionDiff) -> Bool {
  self.conflicts.is_empty()
}
