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

///|
/// Physical lines include the header. A damaged source has no trustworthy
/// original data row count, especially when a quoted cell contains a break.
fn RecoveryAudit::describe(
  self : RecoveryAudit,
  fields : Map[String, Json],
  session : CsvSession,
) -> Unit {
  let reader = session.token_reader.unwrap()
  let lines = if session.saw_header { reader.line } else { 0 }
  let risk = reader.possible_absorbed_lines
  fields["repairs"] = Json::array(self.repairs)
  fields["repairCount"] = Json::number(self.count.to_double())
  fields["needsReview"] = Json::boolean(self.count != 0)
  fields["inputPhysicalLines"] = Json::number(lines.to_double())
  fields["outputDataRows"] = Json::number(session.rows.to_double())
  fields["possibleAbsorbedLines"] = Json::number(risk.to_double())
  fields["possibleRowLoss"] = Json::boolean(risk > 0)
  if risk > 0 {
    fields["warning"] = "A damaged field spans physical lines. It may have absorbed other records. Verify the original rows before use."
  }
}
