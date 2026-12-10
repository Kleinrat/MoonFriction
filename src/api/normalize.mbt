///|
priv struct CsvNormalizer {
  emit : (String) -> Unit
  mut columns : Int32
  mut records : Int32
}

///|
/// Normalize decoded input in the supplied dialect to comma-separated CSV.
/// The callback receives one complete, CRLF-terminated record at a time.
/// Feed chunks with push_csv_chunk, then read the result with finish_csv_stream.
/// On an error the callback may already have received earlier valid records.
#export_name("open_csv_normalizer")
pub fn open_csv_normalizer(
  name : String,
  dialect_json : String,
  emit : (String) -> Unit,
) -> CsvSession {
  let session = new_csv_session(name, dialect_json)
  { ..session, normalizer: Some({ emit, columns: 0, records: 0, }), }
}
