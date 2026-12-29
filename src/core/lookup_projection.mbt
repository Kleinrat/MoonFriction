///|
/// Retain named columns and the physical spans of an already parsed CSV.
/// Input rows may be reused by a scanner. The projection owns its copies.
struct LookupProjection {
  name : String
  columns : Array[String]
  positions : Array[Int32]
  rows : Array[Array[String]]
  spans : Array[(Int32, Int32)]
  mut width : Int32
  mut error : String?
  mut finished : Bool
}

///|
pub fn LookupProjection::new(
  name : String,
  columns : Array[String],
) -> LookupProjection {
  {
    name,
    columns: columns.copy(),
    positions: [],
    rows: [],
    spans: [],
    width: 0,
    error: None,
    finished: false,
  }
}

///|
/// Send the full header first. On data records only the selected columns
/// must contain their text, but the width must include all omitted fields.
pub fn LookupProjection::push(
  self : LookupProjection,
  cells : Array[String],
  first : Int32,
  last : Int32,
) -> Bool {
  if self.finished || self.error is Some(_) {
    return false
  }
  let prior = self.spans.last().map(s => s.1).unwrap_or(0)
  if first <= prior || last < first {
    self.error = Some("Invalid physical CSV line span")
    return false
  }
  if self.width == 0 {
    let seen : Map[String, Int32] = Map([])
    for i, key in cells {
      if key.trim().is_empty() || seen.contains(key) {
        self.error = Some("Empty or repeated column name")
        return false
      }
      seen[key] = i
    }
    if self.columns.is_empty() {
      self.error = Some("Expected a nonempty projection")
      return false
    }
    for key in self.columns {
      guard seen.get(key) is Some(position) else {
        self.error = Some("Unknown or repeated projected column: " + key)
        return false
      }
      seen.remove(key)
      self.positions.push(position)
    }
    self.width = cells.length()
  } else {
    if cells.length() != self.width {
      self.error = Some(
        "Unexpected number of columns at line " + first.to_string(),
      )
      return false
    }
    self.rows.push(self.positions.map(i => cells[i]))
  }
  self.spans.push((first, last))
  true
}

///|
pub fn LookupProjection::finish(
  self : LookupProjection,
) -> Result[LookupTable, String] {
  self.finished = true
  if self.error is Some(message) {
    return Err(self.name + ": " + message)
  }
  if self.spans.is_empty() {
    return Err(self.name + ": missing CSV header")
  }
  Ok({
    table: {
      name: self.name,
      header: self.columns,
      rows: { source: None, data: self.rows, },
    },
    spans: self.spans,
  })
}
