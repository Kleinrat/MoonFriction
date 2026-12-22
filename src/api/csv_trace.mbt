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
  let json = match parse_control_json(options) {
    Ok(value) => value
    Err(reason) => return lookup_error(reason)
  }
  let config : TraceOptions = @json.from_json(json) catch {
    _ => return lookup_error("Invalid CSV trace options")
  }
  let input = match session.trace_inputs(config.tables) {
    Ok(tables) => tables
    Err(e) => return lookup_error(e)
  }
  match @core.trace_csv_dependencies(input, config.relationships) {
    Ok(report) => comparison_report(report.is_clean(), @json.to_json(report))
    Err(e) => lookup_error(e)
  }
}

///|
fn CsvTraceInput::trace_inputs(
  session : CsvTraceInput,
  tables : Array[TraceTableOptions],
) -> Result[Array[@core.TraceTableInput], String] {
  let handles = session.handles
  if handles.length() != tables.length() * 2 {
    return Err("Expected a before and after CSV for each table")
  }
  let input : Array[@core.TraceTableInput] = []
  for i, table in tables {
    let before = match handles[i * 2].value {
      Ok(value) => value
      Err(e) => return Err(e)
    }
    let after = match handles[i * 2 + 1].value {
      Ok(value) => value
      Err(e) => return Err(e)
    }
    input.push({ name: table.name, before, after, keys: table.keys, })
  }
  Ok(input)
}

///|
#derive(@json.FromJson)
priv struct LineageOptions {
  tables : Array[TraceTableOptions]
  relationships : Array[@core.TraceRelationship]
  mappings : Array[@core.LineageMapping]
}

///|
#export_name("lineage_csv_json")
pub fn lineage_csv_json(session : CsvTraceInput, options : String) -> String {
  let json = match parse_control_json(options) {
    Ok(value) => value
    Err(reason) => return lookup_error(reason)
  }
  let config : LineageOptions = @json.from_json(json) catch {
    _ => return lookup_error("Invalid CSV lineage options")
  }
  let input = match session.trace_inputs(config.tables) {
    Ok(tables) => tables
    Err(e) => return lookup_error(e)
  }
  match @core.trace_csv_lineage(input, config.relationships, config.mappings) {
    Ok(report) => comparison_report(report.is_clean(), @json.to_json(report))
    Err(e) => lookup_error(e)
  }
}

///|
/// The CSV state machine still inspects unselected columns. Pass decoded
/// text without its byte-order mark. Use the original physical coordinates.
#export_name("open_projected_lookup_csv")
pub fn open_projected_lookup_csv(
  name : String,
  text : String,
  columns : FixedArray[String],
) -> LookupCsv {
  let selected = Array::from_fixed_array(columns)
  let output = @core.LookupProjection::new(name, selected)
  let session = new_csv_session(name, "{}")
  let scan = {
    ..session,
    scan_columns: Some(selected),
    scan_header: Some((cells, last) => ignore(output.push(cells, 1, last))),
    visit: Some((cells, _, first, last) => {
      ignore(output.push(cells, first, last))
    }),
  }
  ignore(push_csv_chunk(scan, text))
  ignore(finish_csv_stream(scan))
  if scan.fatal is [first, ..] {
    return {
      value: Err(
        name +
        ": CSV line " +
        scan.first_line.to_string() +
        ": " +
        first.message,
      ),
    }
  }
  { value: output.finish(), }
}
