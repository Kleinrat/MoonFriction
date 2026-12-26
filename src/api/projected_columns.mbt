///|
/// Scratch storage shared by count comparison and two-table reconciliation.
/// The recipient must consume the row before the next scan overwrites it.
priv struct ProjectedColumns {
  transient : Bool
  selected : Array[Bool]
  projected_row : Array[String]
}

///|
fn CsvSession::select_columns(
  self : CsvSession,
  header : Array[String],
  keys : Array[String],
) -> Unit {
  self.projected = Some({
    transient: self.lookup is Some({ master: false, .. }),
    selected: header.map(name => keys.contains(name)),
    projected_row: Array::make(header.length(), ""),
  })
}

///|
/// The projection scanner has already verified that every quote is doubled.
fn unescape_projected_key(raw : StringView) -> String {
  let key = StringBuilder()
  let mut skip_second = false
  for c in raw {
    if skip_second {
      skip_second = false
    } else {
      key.write_char(c)
      skip_second = c == '"'
    }
  }
  key.to_string()
}

///|
fn ProjectedColumns::save_projected_key(
  self : ProjectedColumns,
  column : Int32,
  raw : StringView,
) -> Unit {
  if raw != self.projected_row[column][:] {
    // A JS substring can retain its entire input chunk as long as the key
    // lives. V8 already copies substrings up to 12 UTF-16 code units.
    // The cutoff is an allocation heuristic, never a correctness requirement.
    self.projected_row[column] = if self.transient || raw.length() <= 12 {
      raw.to_owned()
    } else {
      String::from_iter(raw.iter())
    }
  }
}

///|
fn CsvSession::finish_projected_record(
  self : CsvSession,
  state : ProjectedColumns,
  terminator : Int32,
) -> Unit {
  if self.scan_header is Some(_) || self.disk_columns is Some(_) {
    self.visit_scan_row(state.projected_row)
  } else if self.lookup is Some(lookup) {
    self.lookup_record(lookup, state.projected_row)
  } else {
    self.count_data_record(
      self.group_counts.unwrap().accumulator.unwrap(),
      state.projected_row,
    )
  }
  if self.fatal.is_empty() {
    self.line += 1
    self.first_line = self.line
    self.after_cr = terminator == 13
  }
}

///|
/// Plain records only need a tight separator scan. Transfer at the first
/// opening quote without rescanning any preceding cell.
fn CsvSession::project_record(
  self : CsvSession,
  state : ProjectedColumns,
  text : String,
  start : Int32,
) -> Int32 {
  let mut field_start = start
  let mut column = 0
  for i in start..<text.length() {
    let c = text.code_unit_at(i).to_int()
    if c == 34 {
      if i != field_start {
        return -1
      }
      return self.quoted_projected_record(state, text, i, column)
    }
    if c != 44 && c != 10 && c != 13 {
      continue
    }
    if column >= state.selected.length() {
      return -1
    }
    if state.selected[column] {
      state.save_projected_key(
        column,
        text.exact_view(start=field_start, end=i),
      )
    }
    column += 1
    if c == 44 {
      field_start = i + 1
      continue
    }
    if column != state.selected.length() {
      return -1
    }
    self.finish_projected_record(state, c)
    return i + 1
  }
  -1
}

///|
/// Continue from the first quoted field in this record.
/// Keep only the requested fields. Commit line numbers and counts only after all
/// fields are delimited, so the general scanner can resume at the original
/// boundary on incomplete or malformed records.
fn CsvSession::quoted_projected_record(
  self : CsvSession,
  state : ProjectedColumns,
  text : String,
  start : Int32,
  first_column : Int32,
) -> Int32 {
  let length = text.length()
  let width = state.selected.length()
  let mut field_start = start
  let mut column = first_column
  let mut extra_lines = 0
  let mut i = start
  while i < length {
    let mut c = text.code_unit_at(i).to_int()
    let mut field_end = i
    let mut doubled_quote = false
    if c == 34 {
      if i != field_start || column >= width {
        return -1
      }
      i += 1
      field_start = i
      while i < length {
        let quoted = text.code_unit_at(i).to_int()
        if quoted == 34 {
          if i + 1 < length && text.code_unit_at(i + 1) == 34 {
            doubled_quote = true
            i += 2
            continue
          }
          break
        }
        if quoted == 13 {
          extra_lines += 1
          if i + 1 < length && text.code_unit_at(i + 1) == 10 {
            i += 1
          }
        } else if quoted == 10 {
          extra_lines += 1
        }
        i += 1
      }
      field_end = i
      i += 1
      if i >= length {
        return -1
      }
      c = text.code_unit_at(i).to_int()
      if c != 44 && c != 10 && c != 13 {
        return -1
      }
    } else if c != 44 && c != 10 && c != 13 {
      i += 1
      continue
    }
    if column >= width {
      return -1
    }
    if state.selected[column] {
      let raw = text.exact_view(start=field_start, end=field_end)
      if doubled_quote {
        state.projected_row[column] = unescape_projected_key(raw)
      } else {
        state.save_projected_key(column, raw)
      }
    }
    column += 1
    i += 1
    if c == 44 {
      field_start = i
      continue
    }
    if column != width {
      return -1
    }
    self.line += extra_lines
    self.finish_projected_record(state, c)
    return i
  }
  -1
}

///|
fn CsvSession::push_projected_chunk(self : CsvSession, text : String) -> Bool {
  let mut i = 0
  while i < text.length() {
    if self.after_cr {
      self.after_cr = false
      if text.code_unit_at(i) == 10 {
        i += 1
        continue
      }
    }
    // A complete record fits the character budget if even the remaining UTF-16
    // units do. Longer tails and records split across chunks use the counter.
    if (self.record_limit == 0 || text.length() - i <= self.record_limit) &&
      self.record_size == 0 &&
      self.position == Start &&
      self.record.is_empty() &&
      self.projected is Some(state) {
      let end = self.project_record(state, text, i)
      if !self.fatal.is_empty() {
        return false
      }
      if end > i {
        i = end
        continue
      }
    }
    // Process a physical line (or the chunk tail) with the original scanner.
    // Its quote and field state decides whether the next line can take the fast path.
    let mut end = i
    while end < text.length() {
      let c = text.code_unit_at(end)
      end += 1
      if c == 10 || c == 13 {
        break
      }
    }
    if !self.push_csv_chars(text.exact_view(start=i, end~)) {
      return false
    }
    i = end
  }
  true
}

///|
/// A field that straddles a chunk still needs quote and line validation.
/// Do not build its text if the header excluded it from the projection.
fn CsvSession::keep_field(self : CsvSession) -> Bool {
  match self.projected {
    None => true
    Some(cols) =>
      self.record.length() < cols.selected.length() &&
      cols.selected[self.record.length()]
  }
}
