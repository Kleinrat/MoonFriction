///|
#derive(Eq)
priv enum CsvPosition {
  Start
  Plain
  Quoted
  AfterQuote
}

///|
/// Opaque JS-host session. Only a partial record and RowValidator state survive a chunk.
struct CsvSession {
  scan_header : ((Array[String], Int32) -> Unit)?
  scan_columns : Array[String]?
  record_limit : Int32
  mut record_size : Int32
  visit : ((Array[String], Int32, Int32, Int32) -> Unit)?
  impact : @core.SchemaImpact?
  validator : @core.RowValidator?
  normalizer : CsvNormalizer?
  recovery : RecoveryAudit?
  projection : DiskProjection?
  group_counts : CsvGroupCounts?
  mut projected : ProjectedColumns?
  disk_columns : Array[Bool]?
  lookup : LookupInput?
  header : Array[String]
  name : String
  settings : @core.TabularCsvSettings
  token_reader : @core.CsvRecordReader?
  mut in_comment : Bool
  mut position : CsvPosition
  mut field : StringBuilder
  mut record : Array[String]
  mut saw_header : Bool
  mut first_line : Int32
  mut line : Int32
  mut escaped : Bool
  mut after_escape_pair : Bool
  mut content_break : Char?
  samples : Map[Int32, (Int32, Int32)]
  review : SampleRecords?
  mut after_cr : Bool
  mut rows : Int32
  mut fatal : Array[@core.Diagnostic]
}

///|
#export_name("open_csv_stream")
pub fn open_csv_stream(
  schema_text : String,
  name : String,
  delimiter : String,
  quote : String,
  limit : Int32,
) -> CsvSession {
  let dialect : Json = {
    "delimiter": delimiter,
    "quoteChar": quote,
    "caseSensitiveHeader": true,
  }
  open_csv_stream_dialect(schema_text, name, dialect.stringify(), limit)
}

///|
#export_name("open_csv_stream_dialect")
pub fn open_csv_stream_dialect(
  schema_text : String,
  name : String,
  dialect_json : String,
  limit : Int32,
) -> CsvSession {
  validation_csv_session(schema_text, name, dialect_json, limit, false)
}

///|
#export_name("open_csv_stream_with_patterns")
pub fn open_csv_stream_with_patterns(
  schema_text : String,
  name : String,
  dialect_json : String,
  limit : Int32,
  patterns : String,
) -> CsvSession {
  validation_csv_session(
    schema_text,
    name,
    dialect_json,
    limit,
    false,
    patterns~,
  )
}

///|
fn validation_csv_session(
  schema_text : String,
  name : String,
  dialect_json : String,
  limit : Int32,
  review : Bool,
  patterns~ : String = "xsd",
) -> CsvSession {
  let session = new_csv_session(name, dialect_json)
  if !session.fatal.is_empty() {
    return session
  }
  let settings = session.settings
  let policy = match host_policy("strict", patterns) {
    Err(error) => {
      session.fatal = [error]
      return session
    }
    Ok(value) => value
  }
  match policy.parse_table_schema(schema_text) {
    Err(errors) => {
      session.fatal = errors
      session
    }
    Ok(schema) => {
      let schema = {
        ..schema,
        missing_values: settings.missing_values(schema.missing_values),
      }
      let header = schema.fields.map(f => f.name)
      let validator = if review {
        @core.RowValidator::for_review(name, schema, header, max_errors=limit)
      } else {
        @core.RowValidator::new(name, schema, header, max_errors=limit)
      }
      match validator {
        Ok(v) => { ..session, header, validator: Some(v), }
        Err(errors) => {
          session.fatal = errors
          session
        }
      }
    }
  }
}

///|
fn new_csv_session(name : String, dialect_json : String) -> CsvSession {
  let value = @json.parse(dialect_json, reject_duplicate_keys=true) catch {
    _ => Json::null()
  }
  let config = if value is Object(_) {
    @core.parse_tabular_csv_settings(value)
  } else {
    Err("Expected a CSV dialect object")
  }
  let settings = match config {
    Ok(v) => v
    Err(_) => @core.parse_tabular_csv_settings(Json::null()).unwrap()
  }
  let session : CsvSession = {
    scan_header: None,
    scan_columns: None,
    visit: None,
    record_limit: 0,
    record_size: 0,
    validator: None,
    normalizer: None,
    recovery: None,
    projection: None,
    group_counts: None,
    projected: None,
    disk_columns: None,
    lookup: None,
    impact: None,
    header: [],
    name,
    settings,
    token_reader: if settings.dialect.supported() {
      None
    } else {
      Some(@core.CsvRecordReader::new(settings))
    },
    in_comment: false,
    position: Start,
    field: StringBuilder(),
    record: [],
    saw_header: !settings.header,
    line: 1,
    first_line: 1,
    escaped: false,
    after_escape_pair: false,
    content_break: None,
    samples: Map([]),
    review: None,
    after_cr: false,
    rows: 0,
    fatal: [],
  }
  if config is Err(message) {
    session.fatal.push({
      code: "unsupported",
      resource: name,
      row: 0,
      field: "dialect",
      message,
    })
  }
  session
}

///|
fn CsvSession::error(
  self : CsvSession,
  message : String,
  code~ : String = "csv",
) -> Unit {
  self.fatal.push({
    code,
    resource: self.name,
    row: if self.saw_header {
      self.rows + 1
    } else {
      0
    },
    field: "",
    message,
  })
}

///|
fn CsvSession::end_field(self : CsvSession) -> Unit {
  self.after_escape_pair = false
  // Keep one extra cell to signal a width error, then only scan syntax.
  // A run of delimiters in a broken row must not allocate an array per cell.
  if self.projected is Some(cols) &&
    self.record.length() > cols.selected.length() {
    self.position = Start
    return
  }
  self.record.push(self.field.to_string())
  self.field = StringBuilder()
  self.position = Start
}

///|
fn CsvSession::end_record(self : CsvSession) -> Unit {
  self.end_field()
  self.commit_record()
}

///|
fn CsvSession::commit_record(self : CsvSession) -> Unit {
  if self.scan_header is Some(header) {
    if self.line <= 0 || self.first_line <= 0 || self.line < self.first_line {
      self.error("CSV exceeds the 32-bit physical line limit")
      return
    }
    if !self.saw_header {
      let used : Map[String, Bool] = Map([])
      for name in self.record {
        if name.trim().is_empty() || used.contains(name) {
          self.error("CSV requires nonempty unique header names", code="header")
          return
        }
        used[name] = true
      }
      self.header.append(self.record)
      self.saw_header = true
      header(self.record, self.line)
      if self.scan_columns is Some(columns) {
        for key in columns {
          if !used.contains(key) {
            self.error("Unknown column: \{key}", code="header")
            return
          }
        }
        self.select_columns(self.header, columns)
      }
    } else {
      if self.record.length() != self.header.length() {
        self.error("unexpected number of columns", code="row-width")
        return
      }
      self.visit_scan_row(self.record)
    }
  } else if self.projection is Some(project) {
    self.project_disk_row(project)
  } else if self.lookup is Some(lookup) {
    self.lookup_record(lookup, self.record)
  } else if self.group_counts is Some(state) {
    self.count_record(state)
  } else if self.normalizer is Some(writer) {
    let width = self.record.length()
    if writer.records == 0 {
      writer.columns = width
    } else if width != writer.columns {
      self.error(
        "Expected " +
        writer.columns.to_string() +
        " fields, found " +
        width.to_string(),
        code="row-width",
      )
      return
    }
    (writer.emit)(@core.encode_csv_record(self.record))
    writer.records += 1
    if self.saw_header {
      self.rows += 1
    } else {
      self.saw_header = true
    }
  } else if !self.saw_header {
    if !self.settings.matches_header(self.record, self.header) {
      self.fatal.push({
        code: "header",
        resource: self.name,
        row: 0,
        field: "",
        message: "Header must match schema fields in order",
      })
    }
    self.saw_header = true
    if self.disk_columns is Some(mask) {
      self.select_external_columns(mask)
    }
  } else {
    if self.rows == 2147483647 ||
      self.line <= 0 ||
      self.first_line <= 0 ||
      self.line < self.first_line {
      self.error(
        "CSV exceeds the 32-bit row or physical line limit",
        code="input",
      )
      return
    }
    self.rows += 1
    match self.visit {
      Some(visit) => visit(self.record, self.rows, self.first_line, self.line)
      None => {
        self.validator.unwrap().feed(self.record)
        if self.validator.unwrap().current_row_sampled() {
          self.samples[self.rows] = (self.first_line, self.line)
          if self.review is Some(records) {
            for cell in self.record {
              records.units += cell.length() + 1
              if records.units > 4194304 {
                self.fatal.push({
                  code: "input",
                  resource: self.name,
                  row: self.rows,
                  field: "",
                  message: "Comparison exceeds the retained record budget. Split the input or review it manually.",
                })
                return
              }
            }
            records.rows[self.rows] = self.record
          }
        }
      }
    }
  }
  self.record_size = 0
  self.record = []
}

///|
fn CsvSession::write_content(self : CsvSession, c : Char) -> Unit {
  if self.keep_field() {
    self.field.write_char(c)
  }
  if c == '\r' || c == '\n' {
    self.content_break = Some(c)
  }
}

///|
/// Text must already be decoded with a stateful UTF-8 decoder.
#export_name("push_csv_chunk")
pub fn push_csv_chunk(session : CsvSession, text : String) -> Bool {
  if !session.fatal.is_empty() {
    return false
  }
  if session.review is Some(review) && review.finished {
    session.error("Cannot append after comparison input finished", code="input")
    return false
  }
  if session.token_reader is Some(reader) {
    return session.read_tokens(reader, text, false)
  }
  if session.group_counts is Some({ finished: true, .. }) && !text.is_empty() {
    session.error("Cannot append to a finished grouped count input")
    return false
  }
  if session.lookup is Some({ finished: true, .. }) && !text.is_empty() {
    session.error("Cannot append to a finished lookup input")
    return false
  }
  if session.lookup is Some(_) ||
    session.group_counts is Some(_) ||
    session.scan_columns is Some(_) ||
    session.disk_columns is Some(_) {
    return session.push_projected_chunk(text)
  }
  session.push_csv_chars(text[:])
}

///|
fn CsvSession::read_tokens(
  self : CsvSession,
  reader : @core.CsvRecordReader,
  text : String,
  eof : Bool,
) -> Bool {
  let result = reader.read(
    text,
    (cells, first, last) => {
      self.first_line = first
      self.line = last
      self.record = cells
      self.commit_record()
      self.fatal.is_empty()
    },
    eof~,
    max_record=self.record_limit,
  )
  match result {
    Ok(keep_going) => keep_going
    Err(message) => {
      self.first_line = reader.first_line
      self.line = reader.line
      if self.review is Some(_) &&
        message == "CSV record exceeds the configured external sort buffer" {
        self.error("CSV record exceeds the comparison limit")
      } else {
        self.error(message)
      }
      false
    }
  }
}

///|
fn CsvSession::push_csv_chars(session : CsvSession, text : StringView) -> Bool {
  for c in text.iter() {
    // Advance only when the next physical line actually starts. At EOF,
    // a break inside an unfinished field still belongs to its last line.
    if session.content_break is Some(previous) {
      session.content_break = None
      if previous != '\r' || c != '\n' {
        session.line += 1
      }
    }
    if session.after_cr {
      session.after_cr = false
      if c == '\n' {
        continue
      }
    }
    if session.in_comment {
      if c == '\r' || c == '\n' {
        session.line += 1
        session.first_line = session.line
        session.in_comment = false
        session.record_size = 0
        session.after_cr = c == '\r'
      }
      continue
    }
    if session.record_limit > 0 {
      session.record_size += 1
      if session.record_size > session.record_limit {
        session.error(
          if session.review is Some(_) {
            "CSV record exceeds the comparison limit"
          } else {
            "CSV record exceeds the configured external sort buffer"
          },
        )
        return false
      }
    }
    if session.escaped {
      session.escaped = false
      session.after_escape_pair = session.position == Quoted &&
        !session.settings.double_quote &&
        session.settings.escape == Some(c)
      session.write_content(c)
      continue
    }
    if session.position == Start {
      if session.record.is_empty() && session.settings.comment == Some(c) {
        session.in_comment = true
        continue
      }
      if !session.record.is_empty() &&
        session.settings.skip_space &&
        c == ' ' &&
        session.settings.escape != Some(c) {
        continue
      }
    }
    if session.settings.escape == Some(c) && session.position != AfterQuote {
      session.escaped = true
      if session.position == Start {
        session.position = Plain
      }
    } else if session.position == Quoted {
      if c == session.settings.dialect.quote_char {
        session.position = AfterQuote
      } else {
        session.after_escape_pair = false
        session.write_content(c)
      }
    } else if c == session.settings.dialect.quote_char &&
      session.position == AfterQuote &&
      (session.settings.double_quote || session.after_escape_pair) {
      if session.keep_field() {
        session.field.write_char(c)
      }
      // A legacy ESC ESC QUOTE QUOTE suffix must close the field here,
      // even when the pair and both quotes arrive in different chunks.
      if session.after_escape_pair {
        session.after_escape_pair = false
      } else {
        session.position = Quoted
      }
    } else if c == session.settings.dialect.delimiter {
      session.end_field()
    } else if c == '\n' || c == '\r' {
      session.end_record()
      if !session.fatal.is_empty() {
        return false
      }
      session.line += 1
      session.first_line = session.line
      session.after_cr = c == '\r'
    } else if c == session.settings.dialect.quote_char &&
      session.position == Start {
      session.position = Quoted
    } else if c == session.settings.dialect.quote_char ||
      session.position == AfterQuote {
      if session.lookup is Some(_) {
        session.error(
          if session.position == AfterQuote {
            "Unexpected character after closing quote"
          } else {
            "Quote inside an unquoted field"
          },
        )
      } else {
        session.error("Unexpected quote or character after closing quote")
      }
      return false
    } else {
      if session.keep_field() {
        session.field.write_char(c)
      }
      session.position = Plain
    }
  }
  true
}

///|
#export_name("finish_csv_stream")
pub fn finish_csv_stream(session : CsvSession) -> String {
  if session.review is Some(review) {
    if review.finished {
      session.error("Comparison input already finished", code="input")
    }
    review.finished = true
  }
  let at_boundary = match session.token_reader {
    Some(reader) => {
      if session.fatal.is_empty() {
        ignore(session.read_tokens(reader, "", true))
      }
      reader.at_boundary
    }
    None => session.position == Start && session.record.is_empty()
  }
  // With no record at all the cursor may be past the last comment.
  // Use the same file-start anchor as csv_table_from_parts for this case.
  let missing_header = (at_boundary || session.token_reader is Some(_)) &&
    !session.saw_header &&
    session.normalizer is None &&
    session.lookup is None &&
    session.scan_header is None
  if session.fatal.is_empty() {
    if session.escaped {
      session.error("Dangling CSV escape character")
    } else if session.position == Quoted {
      session.error("Unterminated quoted field")
    } else if missing_header {
      session.error("No CSV header found", code="header")
    } else if (session.token_reader is None && !at_boundary) ||
      (!session.saw_header && session.scan_header is Some(_)) {
      session.end_record()
    }
  }
  if session.lookup is Some(input) {
    return session.finish_lookup(input)
  }
  fn located(e : @core.Diagnostic, span : (Int32, Int32)?) -> Json {
    let result = @json.to_json(e)
    if result is Object(fields) && span is Some((first, last)) {
      fields["source"] = {
        "path": session.name,
        "startLine": first,
        "endLine": last,
      }
    }
    result
  }
  if !session.fatal.is_empty() {
    return (
      {
        "ok": false,
        "complete": false,
        "rows": session.rows,
        "errors": Json::array(
          session.fatal.map(e => {
            located(
              e,
              if e.code == "header" && missing_header {
                Some((1, 1))
              } else if session.review is Some(_) &&
                e.code == "input" &&
                e.row > 0 {
                session.samples.get(e.row)
              } else if e.code == "csv" ||
                e.code == "header" ||
                e.code == "row-width" ||
                e.code == "group-count" {
                Some((session.first_line, session.line))
              } else {
                None
              },
            )
          }),
        ),
      } : Json).stringify()
  }
  if session.normalizer is Some(writer) {
    let result : Json = {
      "ok": true,
      "complete": true,
      "records": writer.records,
      "rows": session.rows,
      "columns": writer.columns,
    }
    if session.recovery is Some(audit) && result is Object(fields) {
      audit.describe(fields, session)
    }
    return result.stringify()
  }
  if session.impact is Some(impact) {
    let summary = impact.finish()
    return (
      {
        "ok": summary.newly_invalid == 0,
        "complete": true,
        "impact": impact_json(impact, summary),
      } : Json).stringify()
  }
  if session.group_counts is Some(state) {
    state.finished = true
  }
  if session.visit is Some(_) ||
    session.group_counts is Some(_) ||
    session.projection is Some(_) {
    return (
      {
        "ok": true,
        "complete": true,
        "rows": session.rows,
        "errors": [],
        "atRecordBoundary": at_boundary,
      } : Json).stringify()
  }
  let summary = session.validator.unwrap().finish()
  (
    {
      "ok": summary.error_count == 0,
      "complete": true,
      "rows": summary.rows,
      "error_count": Json::number(summary.error_count.to_double()),
      "errors": Json::array(
        summary.errors.map(e => located(e, session.samples.get(e.row))),
      ),
    } : Json).stringify()
}

///|
/// Emit complete records without holding a table. The header callback runs once.
/// Data row numbers and physical start/end lines are all one-based.
#export_name("open_record_scan")
pub fn open_record_scan(
  name : String,
  max_record : Int32,
  header : (FixedArray[String]) -> Unit,
  row : (FixedArray[String], Int32, Int32, Int32) -> Unit,
) -> CsvSession {
  let session = new_csv_session(name, "{}")
  if max_record <= 0 {
    session.error("Expected a positive CSV record limit")
  }
  {
    ..session,
    scan_header: Some((cells, _) => header(FixedArray::from_array(cells))),
    visit: Some((cells, index, first, last) => {
      row(FixedArray::from_array(cells), first, last, index)
    }),
    record_limit: max_record,
  }
}

///|
fn CsvSession::visit_scan_row(self : CsvSession, cells : Array[String]) -> Unit {
  if self.line <= 0 || self.first_line <= 0 || self.line < self.first_line {
    self.error("CSV exceeds the 32-bit physical line limit")
    return
  }
  if self.rows == 2147483647 {
    self.error("CSV exceeds the 32-bit row limit")
    return
  }
  self.rows += 1
  self.visit.unwrap()(cells, self.rows, self.first_line, self.line)
}

///|
/// As open_record_scan, but only materialize requested fields. Preserve header
/// positions and pass empty strings for the remaining cells. Always validate
/// quotes, width, physical lines and the complete record size, even in omissions.
#export_name("open_projected_scan")
pub fn open_projected_scan(
  name : String,
  max_record : Int32,
  columns : FixedArray[String],
  header : (FixedArray[String]) -> Unit,
  row : (FixedArray[String], Int32, Int32, Int32) -> Unit,
) -> CsvSession {
  let session = open_record_scan(name, max_record, header, row)
  { ..session, scan_columns: Some(Array::from_fixed_array(columns)), }
}
