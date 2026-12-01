///|
pub fn open_schema_impact_csv(
  before : String,
  after : String,
  name : String,
  dialect : String,
  limit : Int32,
) -> CsvSession {
  let session = new_csv_session(name, dialect)
  if !session.fatal.is_empty() {
    return session
  }
  let schemas = []
  for (side, raw) in [("old", before), ("new", after)] {
    match @core.parse_table_schema(raw) {
      Err(errors) => {
        session.fatal = errors.map(e => {
          ..e,
          message: side + " schema: " + e.message,
        })
        return session
      }
      Ok(s) =>
        schemas.push({
          ..s,
          missing_values: session.settings.missing_values(s.missing_values),
        })
    }
  }
  let header = schemas[0].fields.map(f => f.name)
  match
    @core.SchemaImpact::new(
      name,
      schemas[0],
      schemas[1],
      header,
      max_examples=limit,
    ) {
    Err(errors) => {
      session.fatal = errors
      session
    }
    Ok(impact) => {
      let visit : (Array[String], Int32, Int32, Int32) -> Unit = (
        row,
        _,
        first,
        last,
      ) => impact.feed(row, lines=(first, last))
      { ..session, header, visit: Some(visit), impact: Some(impact), }
    }
  }
}
