///|
/// Store raw cells only for rows with retained diagnostics. They are not
/// exported in the minimized review report, nor used as hash-only matches.
priv struct SampleRecords {
  rows : Map[Int32, Array[String]]
  schema : String
  dialect : String
  mut finished : Bool
  mut units : Int32
}

///|
pub fn open_review_csv(
  schema : String,
  name : String,
  dialect : String,
) -> CsvSession {
  let session = validation_csv_session(schema, name, dialect, 10000, true)
  {
    ..session,
    review: Some({ rows: Map([]), units: 0, schema, dialect, finished: false, }),
    record_limit: 1048576,
  }
}

///|
fn review_failure(message : String) -> String {
  ({ "ok": false, "complete": false, "message": message } : Json).stringify()
}

///|
fn review_findings(
  session : CsvSession,
) -> Result[Array[@core.RecordFinding], String] {
  guard session.review is Some(records) &&
    session.validator is Some(v) &&
    session.fatal.is_empty() &&
    records.finished else {
    return Err("Both inputs must pass CSV parsing and schema setup")
  }
  let summary = v.finish()
  if summary.error_count > 10000L {
    return Err("Comparison requires all findings. Maximum 10000 per file.")
  }
  let items = []
  for d in summary.errors {
    guard records.rows.get(d.row) is Some(cells) &&
      session.samples.contains(d.row) else {
      return Err("Incomplete issue location")
    }
    items.push(({ identity: cells, diagnostic: d, } : @core.RecordFinding))
  }
  Ok(items)
}

///|
/// Call finish_csv_stream on each review input first. A row can shift after
/// insertion or span physical lines. Include its current physical range.
pub fn review_csv_delta(before : CsvSession, after : CsvSession) -> String {
  guard before.review is Some(a) &&
    after.review is Some(b) &&
    a.schema == b.schema &&
    a.dialect == b.dialect else {
    return review_failure("Both files need exactly the same schema and dialect")
  }
  let old = match review_findings(before) {
    Err(message) => return review_failure(message)
    Ok(old) => old
  }
  let current = match review_findings(after) {
    Err(message) => return review_failure(message)
    Ok(current) => current
  }
  let delta = match
    @core.compare_diagnostics(
      old,
      current,
      before_total=before.validator.unwrap().error_sample().total(),
      after_total=after.validator.unwrap().error_sample().total(),
    ) {
    Err(message) => return review_failure(message)
    Ok(value) => value
  }
  fn details(
    session : CsvSession,
    items : Array[@core.RecordFinding],
    ids : Array[Int32],
  ) -> Json {
    let list = ids.map(i => {
      let d = items[i].diagnostic
      let (first, last) = session.samples[d.row]
      (
        {
          "code": d.code,
          "row": d.row,
          "field": d.field,
          "source": {
            "path": session.name,
            "startLine": first,
            "endLine": last,
          },
        } : Json)
    })
    Json::array(list)
  }
  (
    {
      "ok": delta.introduced.is_empty(),
      "complete": true,
      "before": old.length(),
      "after": current.length(),
      "introduced": details(after, current, delta.introduced),
      "persistent": details(after, current, delta.persistent),
      "absent": details(before, old, delta.absent),
    } : Json).stringify()
}
