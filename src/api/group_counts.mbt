///|
priv struct CsvGroupCounts {
  group_by : Array[String]
  mut accumulator : @core.GroupCountAccumulator?
  mut selected : Array[Bool]
  mut projected_row : Array[String]
  mut finished : Bool
}

///|
/// Start one input of a grouped count comparison. Stateful UTF-8 decoding and
/// CSV framing use the same host/session path as streamed schema validation.
#export_name("open_group_count_csv")
pub fn open_group_count_csv(name : String, groups_json : String) -> CsvSession {
  let session = new_csv_session(name, "{}")
  let group_by : Array[String] = @json.from_json(@json.parse(groups_json)) catch {
    _ => {
      session.error("Expected an array of grouping column names", code="header")
      return session
    }
  }
  {
    ..session,
    group_counts: Some({
      group_by,
      accumulator: None,
      selected: [],
      projected_row: [],
      finished: false,
    }),
  }
}

///|
fn CsvSession::count_record(self : CsvSession, state : CsvGroupCounts) -> Unit {
  match state.accumulator {
    None =>
      match
        @core.GroupCountAccumulator::new(self.name, self.record, state.group_by) {
        Ok(counter) => {
          state.selected = self.record.map(name => state.group_by.contains(name))
          state.projected_row = Array::make(self.record.length(), "")
          state.accumulator = Some(counter)
          self.saw_header = true
        }
        Err(message) => self.error(message, code="header")
      }
    Some(counter) => self.count_data_record(counter, self.record)
  }
}

///|
fn CsvSession::count_data_record(
  self : CsvSession,
  counter : @core.GroupCountAccumulator,
  row : Array[String],
) -> Unit {
  match counter.feed(row, start_line=self.first_line, end_line=self.line) {
    Ok(_) => self.rows += 1
    Err(message) => self.error(message, code="group-count")
  }
}

///|
/// The projection scanner has already verified that every quote is doubled.
fn unescape_group_key(raw : StringView) -> String {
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
fn CsvGroupCounts::save_group_key(
  self : CsvGroupCounts,
  column : Int32,
  raw : StringView,
) -> Unit {
  if raw != self.projected_row[column][:] {
    // A JS substring can retain its entire input chunk as long as the key
    // lives. Copy only the identifier and reuse it on consecutive matches.
    self.projected_row[column] = String::from_iter(raw.iter())
  }
}

///|
fn CsvSession::finish_group_record(
  self : CsvSession,
  state : CsvGroupCounts,
  counter : @core.GroupCountAccumulator,
  terminator : Int32,
) -> Unit {
  self.count_data_record(counter, state.projected_row)
  if self.fatal.is_empty() {
    self.line += 1
    self.first_line = self.line
    self.after_cr = terminator == 13
  }
}

///|
/// Plain records only need a tight separator scan. Transfer at the first
/// opening quote without rescanning any preceding cell.
fn CsvSession::project_group_record(
  self : CsvSession,
  state : CsvGroupCounts,
  counter : @core.GroupCountAccumulator,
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
      return self.quoted_group_record(state, counter, text, i, column)
    }
    if c != 44 && c != 10 && c != 13 {
      continue
    }
    if column >= state.selected.length() {
      return -1
    }
    if state.selected[column] {
      state.save_group_key(column, text.exact_view(start=field_start, end=i))
    }
    column += 1
    if c == 44 {
      field_start = i + 1
      continue
    }
    if column != state.selected.length() {
      return -1
    }
    self.finish_group_record(state, counter, c)
    return i + 1
  }
  -1
}

///|
/// Continue from the first quoted field in this record.
/// Keep only grouping fields. Commit line numbers and counts only after all
/// fields are delimited, so the general scanner can resume at the original
/// boundary on incomplete or malformed records.
fn CsvSession::quoted_group_record(
  self : CsvSession,
  state : CsvGroupCounts,
  counter : @core.GroupCountAccumulator,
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
        state.projected_row[column] = unescape_group_key(raw)
      } else {
        state.save_group_key(column, raw)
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
    self.finish_group_record(state, counter, c)
    return i
  }
  -1
}

///|
fn CsvSession::push_group_chunk(
  self : CsvSession,
  state : CsvGroupCounts,
  text : String,
) -> Bool {
  let mut i = 0
  while i < text.length() {
    if self.after_cr {
      self.after_cr = false
      if text.code_unit_at(i) == 10 {
        i += 1
        continue
      }
    }
    if self.position == Start &&
      self.record.is_empty() &&
      state.accumulator is Some(counter) {
      let end = self.project_group_record(state, counter, text, i)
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
/// Return a comparison only after both inputs have successfully reached EOF.
#export_name("compare_group_count_streams")
pub fn compare_group_count_streams(
  before : CsvSession,
  after : CsvSession,
  min_drop : Int32,
  min_percent : Int32,
) -> String {
  let counters = []
  for session in [before, after] {
    guard session.fatal.is_empty() &&
      session.group_counts
      is Some({ finished: true, accumulator: Some(counter), .. }) else {
      return lookup_error(session.name + ": incomplete grouped count input")
    }
    counters.push(counter)
  }
  match
    @core.compare_group_counts(
      counters[0],
      counters[1],
      min_loss=min_drop,
      min_percent~,
    ) {
    Ok(report) => comparison_report(report.is_clean(), @json.to_json(report))
    Err(message) => lookup_error(message)
  }
}
