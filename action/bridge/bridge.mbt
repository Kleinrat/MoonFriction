///|
#export_name("openCsv")
pub fn open_csv(
  schema : String,
  name : String,
  dialect : String,
  limit : Int32,
) -> @api.CsvSession {
  @api.open_csv_stream_dialect(schema, name, dialect, limit)
}

///|
#export_name("pushCsv")
pub fn push_csv(session : @api.CsvSession, text : String) -> Bool {
  @api.push_csv_chunk(session, text)
}

///|
#export_name("finishCsv")
pub fn finish_csv(session : @api.CsvSession) -> String {
  @api.finish_csv_stream(session)
}
