///|
/// Incremental CSV record reader. Delimiters and terminators are matched
/// directly in the source, without reserving a replacement character.
pub struct CsvRecordReader {
  priv settings : TabularCsvSettings
  priv recovery : CsvRecovery?
  priv mut state : CsvFieldState
  priv mut pending : String
  priv mut cells : Array[String]
  priv mut field : StringBuilder
  priv mut comment : Bool
  priv mut escaped : Bool
  priv mut after_pair : Bool
  priv mut previous : Char
  priv mut skip_lf : Bool
  priv mut size : Int32
  priv mut done : Bool
  mut possible_absorbed_lines : Int32
  mut first_line : Int32
  mut line : Int32
  mut at_boundary : Bool
}

///|
pub fn CsvRecordReader::new(settings : TabularCsvSettings) -> CsvRecordReader {
  CsvRecordReader::make(settings, None)
}

///|
/// Explicitly salvage a default comma CSV. Keep ordinary readers strict.
/// A trailing suffix after a closing quote is literal text. At EOF an open
/// quoted field includes the entire remaining input, including line breaks.
/// The caller must review each repair before accepting the normalized table.
/// The callback reports reason, start line, last physical line and field (1-based).
pub fn CsvRecordReader::recovering(
  notify : (String, Int32, Int32, Int32) -> Unit,
) -> CsvRecordReader {
  CsvRecordReader::make(
    parse_tabular_csv_settings(Json::null()).unwrap(),
    Some({
      notify: repair => {
        notify(repair.kind, repair.first, repair.last, repair.field)
      },
      finish: (_, _) => (),
      literal_suffix_quotes: false,
      records: 0,
      field_line: 1,
    }),
  )
}

///|
fn CsvRecordReader::make(
  settings : TabularCsvSettings,
  recovery : CsvRecovery?,
) -> CsvRecordReader {
  {
    settings,
    recovery,
    state: Start,
    pending: "",
    cells: [],
    field: StringBuilder(),
    comment: false,
    escaped: false,
    after_pair: false,
    previous: ' ',
    skip_lf: false,
    size: 0,
    done: false,
    possible_absorbed_lines: 0,
    first_line: 1,
    line: 1,
    at_boundary: true,
  }
}

///|
fn CsvRecordReader::repair(self : CsvRecordReader, kind : String) -> Bool {
  guard self.recovery is Some(recovery) else { return false }
  let extra_lines = self.line - recovery.field_line
  self.possible_absorbed_lines += extra_lines
  (recovery.notify)({
    kind,
    first: self.first_line,
    last: self.line,
    field: self.cells.length() + 1,
    prior_records: recovery.records,
    extra_lines,
  })
  true
}

///|
/// A physical break advances the cursor only when more input arrives. This
/// counts CRLF once, including inside tokens, comments and escaped fields.
fn CsvRecordReader::advance(self : CsvRecordReader, c : Char) -> Unit {
  if self.previous == '\n' || (self.previous == '\r' && c != '\n') {
    self.line += 1
  }
  if self.at_boundary {
    self.first_line = self.line
    self.at_boundary = false
  }
  self.previous = c
  if !self.comment {
    self.size += 1
  }
}

///|
fn CsvRecordReader::close_field(self : CsvRecordReader) -> Unit {
  self.cells.push(self.field.to_string())
  self.field = StringBuilder()
  self.after_pair = false
  self.state = Start
}

///|
fn CsvRecordReader::emit_row(
  self : CsvRecordReader,
  emit : (Array[String], Int32, Int32) -> Bool,
) -> Bool {
  self.close_field()
  let cells = self.cells
  self.cells = []
  if self.recovery is Some(recovery) {
    recovery.records += 1
  }
  emit(cells, self.first_line, self.line)
}

///|
/// Pass decoded text after removing a file BOM, then finish with eof=true on
/// the final chunk (which may be empty). Emits the header like any other row.
/// Returning false from emit stops the reader permanently and yields Ok(false).
/// On Err inspect first_line and line. After a successful EOF, at_boundary
/// is false for a last record or comment without a complete terminator.
/// max_record limits source characters per record (zero disables the limit).
pub fn CsvRecordReader::read(
  self : CsvRecordReader,
  chunk : String,
  emit : (Array[String], Int32, Int32) -> Bool,
  eof~ : Bool = false,
  max_record~ : Int32 = 0,
) -> Result[Bool, String] {
  if self.done {
    return Err("CSV reader has already stopped")
  }
  // Early exits on a framing error or a stopped callback are terminal.
  self.done = true
  if max_record < 0 {
    return Err("CSV record limit cannot be negative")
  }
  let s = self.settings
  let text = if self.pending.is_empty() { chunk } else { self.pending + chunk }
  self.pending = ""
  let mut i = 0
  while i < text.length() {
    let tail = text[i:]
    guard tail.get_char(0) is Some(c) else {
      return Err("Invalid Unicode in decoded CSV text")
    }
    if self.skip_lf {
      self.skip_lf = false
      if c == '\n' {
        self.previous = c
        i += 1
        continue
      }
    }
    let mut row_end = false
    let mut width = 0
    // Retain legacy precedence when a single-character delimiter is
    // itself the comment marker or a space to skip after a delimiter.
    let comment_start = !self.comment &&
      self.state == Start &&
      self.cells.is_empty() &&
      s.comment == Some(c)
    let padding = !self.comment &&
      self.state == Start &&
      !self.cells.is_empty() &&
      s.skip_space &&
      c == ' ' &&
      s.escape != Some(c)
    if self.state != Quoted && !self.escaped && !comment_start && !padding {
      if s.line_terminator is Some(token) {
        if tail.has_prefix(token) {
          row_end = true
          width = token.length()
        } else if !eof && token[:].has_prefix(tail) {
          self.pending = tail.to_owned()
          break
        }
      } else if c == '\r' || c == '\n' {
        row_end = true
        width = 1
        self.skip_lf = c == '\r'
      }
      if !row_end && !self.comment {
        if tail.has_prefix(s.delimiter) {
          width = s.delimiter.length()
        } else if !eof && s.delimiter[:].has_prefix(tail) {
          self.pending = tail.to_owned()
          break
        }
      }
    }
    if width > 0 {
      for ch in text[i:i + width].iter() {
        self.advance(ch)
      }
      i += width
    } else {
      self.advance(c)
      i += if c.to_int() > 0xFFFF { 2 } else { 1 }
    }
    if self.line <= 0 || self.size < 0 {
      return Err("CSV exceeds the 32-bit physical line or record size limit")
    }
    if max_record > 0 && self.size > max_record {
      return Err("CSV record exceeds the configured external sort buffer")
    }
    if row_end {
      if !self.comment && !self.emit_row(emit) {
        return Ok(false)
      }
      self.comment = false
      self.at_boundary = true
      self.size = 0
    } else if self.comment {
      continue
    } else if width > 0 {
      self.close_field()
    } else if self.escaped {
      self.escaped = false
      self.after_pair = self.state == Quoted &&
        !s.double_quote &&
        s.escape == Some(c)
      self.field.write_char(c)
    } else if comment_start {
      self.comment = true
    } else if padding {
      continue
    } else if s.escape == Some(c) && self.state != Closed {
      self.escaped = true
      if self.state == Start {
        self.state = Unquoted
      }
    } else if self.state == Quoted {
      if c == s.dialect.quote_char {
        self.state = Closed
      } else {
        self.after_pair = false
        self.field.write_char(c)
      }
    } else if self.state == Closed {
      if c != s.dialect.quote_char || (!s.double_quote && !self.after_pair) {
        if !self.repair("trailing-text") {
          return Err("Unexpected character after closing quote")
        }
        self.state = if self.recovery
          is Some({ literal_suffix_quotes: true, .. }) {
          RecoveredSuffix
        } else {
          Unquoted
        }
        self.field.write_char(c)
        continue
      }
      self.field.write_char(c)
      // Legacy ESC ESC QUOTE QUOTE closes here, unlike a doubled quote.
      if !self.after_pair {
        self.state = Quoted
      }
      self.after_pair = false
    } else if self.state == RecoveredSuffix {
      // The reference reader treats the whole suffix as data, including
      // later quotes. A delimiter still resets the next field to Start.
      self.field.write_char(c)
    } else if c == s.dialect.quote_char {
      if self.state != Start {
        return Err("Quote inside an unquoted field")
      }
      if self.recovery is Some(recovery) {
        recovery.field_line = self.line
      }
      self.state = Quoted
    } else {
      self.state = Unquoted
      self.field.write_char(c)
    }
  }
  if eof {
    if self.escaped {
      return Err("Dangling CSV escape character")
    }
    if self.state == Quoted {
      if !self.repair("unclosed-quote") {
        return Err("Unterminated quoted field")
      }
    }
    if !self.at_boundary && !self.comment && !self.emit_row(emit) {
      return Ok(false)
    }
    if self.recovery is Some(recovery) {
      (recovery.finish)(self.line, recovery.records)
    }
  }
  self.done = eof
  Ok(true)
}

///|
fn decode_token_csv(
  settings : TabularCsvSettings,
  name : String,
  text : String,
  on_span? : (Int32, Int32) -> Unit,
  reader~ : CsvRecordReader = CsvRecordReader::new(settings),
) -> Result[InputTable, String] {
  let rows = []
  let mut header = []
  let content = if text.has_prefix("\uFEFF") {
    text[1:].to_owned()
  } else {
    text
  }
  let result = reader.read(
    content,
    (cells, first, last) => {
      if on_span is Some(emit) {
        emit(first, last)
      }
      if header.is_empty() {
        header = cells
      } else {
        rows.push(cells)
      }
      true
    },
    eof=true,
  )
  if result is Err(message) {
    if on_span is Some(emit) {
      emit(reader.first_line, reader.line)
    }
    return Err(message)
  }
  Ok({ name, header, rows, })
}
