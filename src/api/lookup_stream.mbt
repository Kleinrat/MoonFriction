///|
/// A single index is passed on from the master reader to the detail reader.
/// Keep structural errors separate from key selection so a malformed table
/// cannot produce a partial report or be hidden by an unknown key column.
priv struct LookupInput {
  index : @core.LookupAccumulator
  master : Bool
  keys : Array[String]
  positions : Array[Int32]
  probe : Array[String]
  mut width : Int32
  mut shape_error : String?
  mut key_error : String?
  mut finished : Bool
  mut handed_off : Bool
}

///|
fn lookup_reader(
  session : CsvSession,
  index : @core.LookupAccumulator,
  keys : Array[String],
  master : Bool,
  key_error : String?,
) -> CsvSession {
  {
    ..session,
    lookup: Some({
      index,
      master,
      keys,
      positions: [],
      probe: Array::make(keys.length(), ""),
      width: 0,
      shape_error: None,
      key_error,
      finished: false,
      handed_off: false,
    }),
  }
}

///|
#export_name("open_reconcile_master")
pub fn open_reconcile_master(
  name : String,
  keys_json : String,
  limit : Int32,
  trim_keys : Bool,
) -> CsvSession {
  make_lookup_master(name, keys_json, n => {
    @core.LookupAccumulator::new(n, max_examples=limit, trim_keys~)
  })
}

///|
/// The caller must discard staged output unless both streams finish successfully.
#export_name("open_reconcile_export")
pub fn open_reconcile_export(
  name : String,
  keys_json : String,
  trim_keys : Bool,
  format : String,
  master_uri : String,
  detail_uri : String,
  write_chunk : (String) -> Unit,
) -> CsvSession {
  make_lookup_master(name, keys_json, n => {
    match format {
      "csv" => @core.LookupAccumulator::csv_writer(n, write_chunk, trim_keys~)
      "sarif" =>
        @core.LookupAccumulator::sarif_writer(
          n,
          write_chunk,
          master_uri~,
          detail_uri~,
          trim_keys~,
        )
      _ => Err("Expected csv or sarif")
    }
  })
}

///|
fn make_lookup_master(
  name : String,
  keys_json : String,
  build : (Int32) -> Result[@core.LookupAccumulator, String],
) -> CsvSession {
  let session = new_csv_session(name, "{}")
  let keys : Array[String] = @json.from_json(@json.parse(keys_json)) catch {
    _ => {
      session.error("Expected a JSON array of column names")
      return session
    }
  }
  match build(keys.length()) {
    Err(e) => {
      session.error(e)
      session
    }
    Ok(index) => lookup_reader(session, index, keys, true, None)
  }
}

///|
#export_name("open_reconcile_detail")
pub fn open_reconcile_detail(
  master : CsvSession,
  name : String,
  keys_json : String,
) -> CsvSession {
  let session = new_csv_session(name, "{}")
  guard master.fatal.is_empty() &&
    master.lookup is Some(input) &&
    input.master &&
    input.finished &&
    !input.handed_off &&
    input.shape_error is None else {
    session.error("Expected one successfully completed master input")
    return session
  }
  let keys : Array[String] = @json.from_json(@json.parse(keys_json)) catch {
    _ => {
      session.error("Expected a JSON array of column names")
      return session
    }
  }
  if input.keys.length() != keys.length() {
    session.error("Expected equally many nonempty key columns")
    return session
  }
  input.handed_off = true
  lookup_reader(session, input.index, keys, false, input.key_error)
}

///|
fn CsvSession::lookup_record(
  self : CsvSession,
  input : LookupInput,
  row : Array[String],
) -> Unit {
  if !self.saw_header {
    self.saw_header = true
    input.width = row.length()
    let seen : Map[String, Int32] = Map([])
    for i, column in row {
      if column.trim().is_empty() || seen.contains(column) {
        input.shape_error = Some("empty or repeated column name")
        return
      }
      seen[column] = i
    }
    self.select_columns(row, input.keys)
    if input.key_error is Some(_) {
      return
    }
    for key in input.keys {
      match seen.get(key) {
        Some(pos) if !input.positions.contains(pos) => input.positions.push(pos)
        _ => {
          input.key_error = Some(
            self.name + ": unknown or repeated key column: " + key,
          )
          return
        }
      }
    }
    return
  }
  if input.shape_error is Some(_) {
    return
  }
  if row.length() != input.width {
    input.shape_error = Some(
      "CSV line " +
      self.first_line.to_string() +
      " has an unexpected number of columns",
    )
    return
  }
  if input.key_error is Some(_) {
    return
  }
  for i, pos in input.positions {
    input.probe[i] = row[pos]
  }
  match
    input.index.feed(
      input.probe,
      master=input.master,
      start_line=self.first_line,
      end_line=self.line,
    ) {
    Ok(_) => self.rows += 1
    Err(e) => self.error(e)
  }
}

///|
fn CsvSession::finish_lookup(self : CsvSession, input : LookupInput) -> String {
  input.finished = true
  if !self.fatal.is_empty() {
    return lookup_error(self.name + ": " + self.fatal[0].message)
  }
  if !self.saw_header {
    input.shape_error = Some("missing CSV header")
  }
  if input.shape_error is Some(message) {
    return lookup_error(self.name + ": " + message)
  }
  if input.master {
    return ({ "complete": true, "rows": self.rows } : Json).stringify()
  }
  if input.key_error is Some(message) {
    return lookup_error(message)
  }
  match input.index.finish() {
    Err(message) => lookup_error(message)
    Ok(report) => comparison_report(report.is_clean(), @json.to_json(report))
  }
}
