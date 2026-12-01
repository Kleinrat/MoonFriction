///|
/// In-memory CSV with positions of data records. Header access returns a copy.
pub struct LookupTable {
  priv table : InputTable
  priv spans : Array[(Int32, Int32)]
}

///|
pub fn LookupTable::columns(self : LookupTable) -> Array[String] {
  self.table.header.copy()
}

///|
pub fn LookupTable::from_csv(
  name : String,
  csv : String,
) -> Result[LookupTable, String] {
  let spans = []
  let table = match
    csv_input(name, csv, default_csv_dialect(), None, false, on_span=(
      start,
      end,
    ) => spans.push((start, end))) {
    Err(message) => return Err(name + ": " + message)
    Ok(value) => value
  }
  let names : @hashset.HashSet[String] = @hashset.HashSet([])
  if table.header.is_empty() || spans.is_empty() {
    return Err(name + ": missing CSV header")
  }
  for column in table.header {
    if column.trim().is_empty() || !names.insert_and_check(column) {
      return Err(name + ": empty or repeated column name")
    }
  }
  if spans.length() != table.rows.length() + 1 {
    return Err(name + ": record and line counts disagree")
  }
  for index, row in table.rows {
    if row.length() != table.header.length() {
      let (line, _) = spans[index + 1]
      return Err(
        name +
        ": CSV line " +
        line.to_string() +
        " has an unexpected number of columns",
      )
    }
  }
  Ok({ table, spans, })
}

///|
#derive(ToJson, Eq, Debug)
pub(all) struct LookupExample {
  key : Array[String]
  lines : (Int32, Int32)
  master_lines : Array[(Int32, Int32)]
}

///|
#derive(ToJson, Eq, Debug)
pub(all) struct LookupGroup {
  mut count : Int32
  examples : Array[LookupExample]
}

///|
#derive(ToJson, Eq, Debug)
pub(all) struct LookupReport {
  master_rows : Int32
  detail_rows : Int32
  matched : Int32
  missing_reference : LookupGroup
  ambiguous_reference : LookupGroup
  empty_reference : LookupGroup
  duplicate_master : LookupGroup
  empty_master : LookupGroup
  unused_master_keys : LookupGroup
}

///|
priv struct LookupEntry {
  key : Array[String]
  first : (Int32, Int32)
  mut second : (Int32, Int32)?
  mut used : Bool
}

///|
fn LookupGroup::new() -> LookupGroup {
  { count: 0, examples: [], }
}

///|
fn LookupGroup::add(
  self : LookupGroup,
  limit : Int32,
  key : Array[String],
  lines : (Int32, Int32),
  master_lines : Array[(Int32, Int32)],
) -> Unit {
  self.count += 1
  if self.count <= limit {
    self.examples.push({ key, lines, master_lines, })
  }
}

///|
fn LookupTable::positions(
  self : LookupTable,
  columns : Array[String],
) -> Result[Array[Int32], String] {
  let result = []
  for column in columns {
    match self.table.header.search(column) {
      Some(i) if !result.contains(i) => result.push(i)
      _ =>
        return Err(
          self.table.name + ": unknown or repeated key column: " + column,
        )
    }
  }
  Ok(result)
}

///|
/// Reconcile textual identifiers, including tuple keys. Empty components never match;
/// leading zeros, whitespace and case are significant. Examples are capped per category.
pub fn reconcile_tables(
  master : LookupTable,
  master_columns : Array[String],
  detail : LookupTable,
  detail_columns : Array[String],
  max_examples~ : Int32 = 5,
) -> Result[LookupReport, String] {
  if max_examples < 0 ||
    master_columns.is_empty() ||
    master_columns.length() != detail_columns.length() {
    return Err(
      "Expected equally many nonempty key columns and a nonnegative sample limit",
    )
  }
  let m = match master.positions(master_columns) {
    Ok(p) => p
    Err(e) => return Err(e)
  }
  let d = match detail.positions(detail_columns) {
    Ok(p) => p
    Err(e) => return Err(e)
  }
  let index : Map[Array[String], LookupEntry] = Map([])
  let order = []
  let duplicate_master = LookupGroup::new()
  let empty_master = LookupGroup::new()
  for i, row in master.table.rows {
    let key = m.map(pos => row[pos])
    let lines = master.spans[i + 1]
    if key.contains("") {
      empty_master.add(max_examples, key, lines, [])
    } else if index.get(key) is Some(entry) {
      if entry.second is None {
        entry.second = Some(lines)
      }
      duplicate_master.add(max_examples, key, lines, [entry.first])
    } else {
      let entry = { key, first: lines, second: None, used: false, }
      index[key] = entry
      order.push(entry)
    }
  }
  let missing_reference = LookupGroup::new()
  let ambiguous_reference = LookupGroup::new()
  let empty_reference = LookupGroup::new()
  let mut matched = 0
  for i, row in detail.table.rows {
    let key = d.map(pos => row[pos])
    let lines = detail.spans[i + 1]
    if key.contains("") {
      empty_reference.add(max_examples, key, lines, [])
    } else if index.get(key) is Some(entry) {
      entry.used = true
      if entry.second is Some(other) {
        ambiguous_reference.add(max_examples, key, lines, [entry.first, other])
      } else {
        matched += 1
      }
    } else {
      missing_reference.add(max_examples, key, lines, [])
    }
  }
  let unused_master_keys = LookupGroup::new()
  for entry in order {
    if !entry.used {
      unused_master_keys.add(max_examples, entry.key, entry.first, [])
    }
  }
  Ok({
    master_rows: master.table.rows.length(),
    detail_rows: detail.table.rows.length(),
    matched,
    missing_reference,
    ambiguous_reference,
    empty_reference,
    duplicate_master,
    empty_master,
    unused_master_keys,
  })
}
