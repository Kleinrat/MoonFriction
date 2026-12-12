///|
priv struct CsvGroupCounts {
  group_by : Array[String]
  mut accumulator : @core.GroupCountAccumulator?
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
    group_counts: Some({ group_by, accumulator: None, finished: false, }),
  }
}

///|
fn CsvSession::count_record(self : CsvSession, state : CsvGroupCounts) -> Unit {
  match state.accumulator {
    None =>
      match
        @core.GroupCountAccumulator::new(self.name, self.record, state.group_by) {
        Ok(counter) => {
          self.select_columns(self.record, state.group_by)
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
