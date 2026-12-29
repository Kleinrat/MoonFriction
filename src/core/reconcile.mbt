///|
/// In-memory CSV with positions of data records. Header access returns a copy.
struct LookupTable {
  table : LookupData
  spans : Array[(Int32, Int32)]
}

///|
pub fn LookupTable::columns(self : LookupTable) -> Array[String] {
  self.table.header.copy()
}

///|
/// The framing pass records the header boundary and the first ragged record.
/// Do not report a width error until framing and header checks both succeed.
priv struct LookupLayout {
  ends : Array[Int32]
  bom : Int32
  mut width : Int32
  mut ragged : Int32
}

///|
fn LookupLayout::record(
  self : LookupLayout,
  width : Int32,
  line : Int32,
  end : Int32,
) -> Unit {
  self.ends.push(end + self.bom)
  if self.width == 0 {
    self.width = width
  } else if self.ragged == 0 && self.width != width {
    self.ragged = line
  }
}

///|
priv struct LookupData {
  name : String
  header : Array[String]
  rows : LookupRecords
}

///|
/// One end offset per logical record, including the header. Embedded newlines
/// are already accounted for by the strict framing scan.
priv struct LookupSource {
  text : String
  ends : Array[Int32]
}

///|
fn LookupSource::start(self : LookupSource, i : Int32) -> Int32 {
  let end = self.ends[i]
  if self.text.code_unit_at(end) == 13 && self.text.code_unit_at(end + 1) == 10 {
    end + 2
  } else {
    end + 1
  }
}

///|
/// A version comparison can read rows independently. Consumers requiring
/// random cell access still get one materialized table, releasing the source.
priv struct LookupRecords {
  mut source : LookupSource?
  data : Array[Array[String]]
}

///|
fn LookupRecords::length(self : LookupRecords) -> Int32 {
  match self.source {
    None => self.data.length()
    Some(source) => source.ends.length() - 1
  }
}

///|
fn LookupRecords::materialize(self : LookupRecords) -> Array[Array[String]] {
  if self.source is Some(source) {
    let decoder = LookupRows::new()
    let n = source.ends.length() - 1
    self.data.reserve_capacity(n)
    for i in 0..<n {
      self.data.push(
        decoder.read(source.text, source.start(i), source.ends[i + 1]).copy(),
      )
    }
    self.source = None
  }
  self.data
}

///|
#alias("_[_]")
fn LookupRecords::at(self : LookupRecords, i : Int32) -> Array[String] {
  self.materialize()[i]
}

///|
fn LookupRecords::iter(self : LookupRecords) -> Iter[Array[String]] {
  self.materialize().iter()
}

///|
fn LookupRecords::iter2(self : LookupRecords) -> Iter2[Int32, Array[String]] {
  self.materialize().iter2()
}

///|
/// Per-comparison state. Projected tables already own decoded cells. A CSV
/// cursor keeps only the boundaries of the current record and can skip the
/// tail after the last selected column. No scratch array escapes the cursor.
priv struct LookupCursor {
  rows : LookupRecords
  reader : LookupRows
  stops : Array[Int32]
  mut index : Int32
}

///|
fn LookupCursor::new(rows : LookupRecords) -> LookupCursor {
  { rows, reader: LookupRows::new(), stops: [], index: -1, }
}

///|
fn LookupCursor::seek(
  self : LookupCursor,
  row : Int32,
  through~ : Int32 = -1,
) -> Unit {
  self.index = row
  guard self.rows.source is Some(s) else { return }
  let start = s.start(row)
  let end = s.ends[row + 1]
  let stops = self.stops
  stops.clear()
  stops.push(start - 1)
  let mut quoted = false
  for i in start..<end {
    let c = s.text.code_unit_at(i)
    if c == 34 {
      quoted = !quoted
    } else if c == 44 && !quoted {
      stops.push(i)
      if stops.length() - 2 == through {
        return
      }
    }
  }
  stops.push(end)
}

///|
fn LookupCursor::raw(
  self : LookupCursor,
  source : LookupSource,
  col : Int32,
) -> StringView {
  source.text[self.stops[col] + 1:self.stops[col + 1]]
}

///|
fn LookupCursor::value(self : LookupCursor, col : Int32) -> String {
  match self.rows.source {
    Some(s) => self.reader.decode(self.raw(s, col))
    None => self.rows.data[self.index][col]
  }
}

///|
fn LookupCursor::project(
  self : LookupCursor,
  row : Int32,
  positions : Array[Int32],
  through : Int32,
) -> Array[String] {
  self.seek(row, through~)
  positions.map(col => self.value(col))
}

///|
fn last_position(positions : Array[Int32]) -> Int32 {
  positions.fold(init=0, (n, col) => n.max(col))
}

///|
priv struct LookupRows {
  cells : Array[String]
  recent : FixedArray[String]
}

///|
fn LookupRows::new(slots~ : Int32 = 1024) -> LookupRows {
  { cells: [], recent: FixedArray::make(slots, ""), }
}

///|
/// A bounded cache for recurring short values. The slot is only a hint.
/// A collision can evict a string but never identifies two distinct values.
fn LookupRows::own(self : LookupRows, value : StringView) -> String {
  let n = value.length()
  if n == 0 {
    return ""
  }
  if n > 32 {
    return value.to_owned()
  }
  let slot = (
      n * 31 +
      value.code_unit_at(0).to_int() * 131 +
      value.code_unit_at(n - 1).to_int()
    ) %
    self.recent.length()
  let hit = self.recent[slot]
  if value.equal_to_string(hit) {
    return hit
  }
  let owned = value.to_owned()
  self.recent[slot] = owned
  owned
}

///|
/// The framing scan guarantees every interior quote is doubled. Copy runs
/// of ordinary text verbatim, including CRLF and surrogate pairs.
fn LookupRows::decode(self : LookupRows, raw : StringView) -> String {
  guard raw.has_prefix("\"") else { return self.own(raw) }
  let inner = raw[1:raw.length() - 1]
  guard inner.find_code_unit(34) is Some(first) else { return self.own(inner) }
  let buffer = StringBuilder(capacity=inner.length())
  let mut i = first
  let mut start = 0
  while i < inner.length() {
    if inner.code_unit_at(i) == 34 {
      if start < i {
        buffer.write_view(inner[start:i])
      }
      buffer.write_char('"')
      i += 2
      start = i
    } else {
      i += 1
    }
  }
  buffer.write_view(inner[start:])
  buffer.to_string()
}

///|
/// Decode a single validated logical record, including an empty record or
/// a trailing empty field.
fn LookupRows::read(
  self : LookupRows,
  text : String,
  from : Int32,
  end : Int32,
) -> Array[String] {
  self.cells.clear()
  let mut start = from
  let mut quoted = false
  for i in from..<end {
    let c = text.code_unit_at(i)
    if c == 34 {
      quoted = !quoted
    } else if !quoted && c == 44 {
      self.cells.push(self.decode(text[start:i]))
      start = i + 1
    }
  }
  self.cells.push(self.decode(text[start:end]))
  self.cells
}

///|
fn LookupLayout::header(self : LookupLayout, text : String) -> Array[String] {
  if self.ends.is_empty() {
    return []
  }
  LookupRows::new(slots=16).read(text, 0, self.ends[0] - self.bom)
}

///|
/// Wide tables with many repeated short cells may be cheaper as shared
/// strings than UTF-16 text. Estimate the storage of 32 evenly spaced
/// records. The estimate only selects storage after full syntax validation.
/// Charge for distinct adjacent strings and changes from the previous sample.
fn LookupSource::prefer_shared_cells(
  self : LookupSource,
  width : Int32,
) -> Bool {
  let n = self.ends.length() - 1
  if width > 4096 ||
    n < 32 ||
    self.text.length() < 32768 ||
    self.text.length() / n / 4 <= width {
    return false
  }
  let previous = FixedArray::make(width, "")
  let decoder = LookupRows::new()
  let mut cost = 0
  let mut units = 0
  for sample in 0..<32 {
    let i = sample * (n / 32)
    let start = self.start(i)
    let end = self.ends[i + 1]
    if end - start > 4096 {
      return false
    }
    units += end - start
    // Allow for a row object, pointers and non-shared short string objects.
    cost += 32 + 8 * width
    for j, value in decoder.read(self.text, start, end) {
      if value.length() > 32 {
        return false
      }
      if value != previous[j] && (j == 0 || value != previous[j - 1]) {
        cost += 24 + 2 * value.length()
      }
      previous[j] = value
    }
  }
  // Require a margin to account for collisions in the bounded string cache.
  cost * 5 < units * 8
}

///|
pub fn LookupTable::from_csv(
  name : String,
  csv : String,
) -> Result[LookupTable, String] {
  let spans = []
  let layout : LookupLayout = {
    ends: [],
    bom: if csv.has_prefix("\uFEFF") {
      1
    } else {
      0
    },
    width: 0,
    ragged: 0,
  }
  let table = match
    csv_input(name, csv, default_csv_dialect(), None, false, layout~, on_span=(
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
  if spans.length() != layout.ends.length() {
    return Err(name + ": record and line counts disagree")
  }
  if layout.ragged != 0 {
    return Err(
      name +
      ": CSV line " +
      layout.ragged.to_string() +
      " has an unexpected number of columns",
    )
  }
  let source : LookupSource = { text: csv, ends: layout.ends, }
  let rows : LookupRecords = { source: Some(source), data: [], }
  if source.prefer_shared_cells(table.header.length()) {
    ignore(rows.materialize())
  }
  Ok({ table: { name, header: table.header, rows, }, spans, })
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
fn LookupGroup::new() -> LookupGroup {
  { count: 0, examples: [], }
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
#derive(ToJson, Eq, Debug)
pub(all) struct LookupPreview {
  examples : Array[Array[String]]
  whitespace_rows : Int32
}

///|
/// All White_Space code points fit in UTF-16's BMP, including no-break and ideographic spaces.
fn trim_identifier(value : String) -> StringView {
  value.trim(
    chars="\u0009\u000A\u000B\u000C\u000D\u0020\u0085\u00A0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200A\u2028\u2029\u202F\u205F\u3000",
  )
}

///|
/// Inspect original identifiers before choosing how to compare them.
pub fn LookupTable::preview_keys(
  self : LookupTable,
  columns : Array[String],
) -> Result[LookupPreview, String] {
  if columns.is_empty() {
    return Err("Select at least one key column")
  }
  let positions = match self.positions(columns) {
    Ok(p) => p
    Err(e) => return Err(e)
  }
  let examples = []
  let mut whitespace_rows = 0
  for row in self.table.rows {
    if examples.length() < 3 {
      examples.push(positions.map(i => row[i]))
    }
    if positions.any(i => trim_identifier(row[i]).length() != row[i].length()) {
      whitespace_rows += 1
    }
  }
  Ok({ examples, whitespace_rows, })
}

///|
pub fn LookupReport::is_clean(self : LookupReport) -> Bool {
  self.matched == self.detail_rows &&
  self.duplicate_master.count == 0 &&
  self.empty_master.count == 0
}

///|
/// Reconcile textual identifiers, including tuple keys. Empty components never match;
/// leading zeros and case are significant. trim_keys opts into boundary whitespace removal. Examples are capped per category.
pub fn reconcile_tables(
  master : LookupTable,
  master_columns : Array[String],
  detail : LookupTable,
  detail_columns : Array[String],
  max_examples~ : Int32 = 5,
  trim_keys~ : Bool = false,
) -> Result[LookupReport, String] {
  run_lookup(
    master,
    master_columns,
    detail,
    detail_columns,
    max_examples,
    trim_keys,
    None,
  )
}

///|
#derive(Eq)
priv enum LookupFinding {
  MissingReference
  AmbiguousReference
  EmptyReference
  DuplicateMaster
  EmptyMaster
  UnusedMaster
}

///|
fn LookupFinding::is_master(self : LookupFinding) -> Bool {
  match self {
    DuplicateMaster | EmptyMaster | UnusedMaster => true
    MissingReference | AmbiguousReference | EmptyReference => false
  }
}

///|
fn run_lookup(
  master : LookupTable,
  master_columns : Array[String],
  detail : LookupTable,
  detail_columns : Array[String],
  max_examples : Int32,
  trim_keys : Bool,
  visit : ((LookupFinding, LookupExample) -> Unit)?,
  on_ready? : () -> Unit,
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
  if on_ready is Some(start) {
    start()
  }
  let acc = LookupAccumulator::new(m.length(), max_examples~, trim_keys~).unwrap()
  acc.visit = visit
  let key = Array::make(m.length(), "")
  for i, row in master.table.rows {
    for j, pos in m {
      key[j] = row[pos]
    }
    let (start, end) = master.spans[i + 1]
    acc.observe(true, key, start, end)
  }
  for i, row in detail.table.rows {
    for j, pos in d {
      key[j] = row[pos]
    }
    let (start, end) = detail.spans[i + 1]
    acc.observe(false, key, start, end)
  }
  acc.finish()
}
