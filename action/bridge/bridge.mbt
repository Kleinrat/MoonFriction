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

///|
#export_name("openReview")
pub fn open_review(
  schema : String,
  name : String,
  dialect : String,
) -> @api.CsvSession {
  @api.open_review_csv(schema, name, dialect)
}

///|
#export_name("reviewDelta")
pub fn review_delta(
  before : @api.CsvSession,
  after : @api.CsvSession,
) -> String {
  @api.review_csv_delta(before, after)
}
