///|
priv struct CsvGroupCounts {
  group_by : Array[String]
  mut accumulator : @core.GroupCountAccumulator?
  mut selected : Array[Bool]
  mut plain_row : Array[String]
  mut finished : Bool
}

///|
/// Start one input of a grouped count comparison. Stateful UTF-8 decoding and
/// CSV framing use the same host/session path as streamed schema validation.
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
      plain_row: [],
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
          state.plain_row = Array::make(self.record.length(), "")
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
/// Consume one complete unquoted data record with the counts dialect. A zero
/// advance leaves the parser at the original boundary for the general scanner.
/// Only selected cells are materialized; even discarded cells are checked for
/// unexpected quotes, separators and the required row width.
fn CsvSession::plain_group_record(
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
      return start
    }
    if c != 44 && c != 10 && c != 13 {
      continue
    }
    if column >= state.selected.length() {
      return start
    }
    if state.selected[column] {
      let value = text.exact_view(start=field_start, end=i)
      if value != state.plain_row[column][:] {
        // A JS substring may retain its entire input chunk as long as the key
        // lives. Copy only the identifier and reuse it on consecutive matches.
        state.plain_row[column] = String::from_iter(value.iter())
      }
    }
    column += 1
    if c == 44 {
      field_start = i + 1
      continue
    }
    if column != state.selected.length() {
      return start
    }
    self.count_data_record(counter, state.plain_row)
    if self.fatal.is_empty() {
      self.line += 1
      self.first_line = self.line
      self.after_cr = c == 13
    }
    return i + 1
  }
  start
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
      let end = self.plain_group_record(state, counter, text, i)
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
