///|
#derive(@json.FromJson)
priv struct TraceTableOptions {
  name : String
  keys : Array[String]
}

///|
#derive(@json.FromJson)
priv struct TraceOptions {
  tables : Array[TraceTableOptions]
  relationships : Array[@core.TraceRelationship]
}

///|
pub struct CsvTraceInput {
  priv handles : Array[LookupCsv]
}

///|
#export_name("open_csv_trace")
pub fn open_csv_trace() -> CsvTraceInput {
  { handles: [], }
}

///|
#export_name("add_trace_csv")
pub fn add_trace_csv(session : CsvTraceInput, csv : LookupCsv) -> Unit {
  session.handles.push(csv)
}

///|
#export_name("trace_csv_json")
pub fn trace_csv_json(session : CsvTraceInput, options : String) -> String {
  let handles = session.handles
  let config : TraceOptions = @json.from_json(@json.parse(options)) catch {
    _ => return lookup_error("Invalid CSV trace options")
  }
  if handles.length() != config.tables.length() * 2 {
    return lookup_error("Expected a before and after CSV for each table")
  }
  let input : Array[@core.TraceTableInput] = []
  for i, table in config.tables {
    let before = match handles[i * 2].value {
      Ok(value) => value
      Err(e) => return lookup_error(e)
    }
    let after = match handles[i * 2 + 1].value {
      Ok(value) => value
      Err(e) => return lookup_error(e)
    }
    input.push({ name: table.name, before, after, keys: table.keys, })
  }
  match @core.trace_csv_dependencies(input, config.relationships) {
    Ok(report) => comparison_report(report.is_clean(), @json.to_json(report))
    Err(e) => lookup_error(e)
  }
}
