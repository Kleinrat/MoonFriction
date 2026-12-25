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

///|
/// An opt-in recovery session, separate from validation. Report at most
/// twenty locations; retain the total count even for very damaged files.
#export_name("open_csv_recovery")
pub fn open_csv_recovery(name : String, emit : (String) -> Unit) -> CsvSession {
  let session = open_csv_normalizer(name, "{}", emit)
  let audit : RecoveryAudit = { repairs: [], count: 0, }
  let reader = @core.CsvRecordReader::recovering((kind, first, last, field) => {
    audit.count += 1
    if audit.repairs.length() < 20 {
      audit.repairs.push({
        "reason": kind,
        "startLine": first,
        "endLine": last,
        "field": field,
      })
    }
  })
  { ..session, token_reader: Some(reader), recovery: Some(audit), }
}

///|
priv struct RecoveryAudit {
  repairs : Array[Json]
  mut count : Int64
}
