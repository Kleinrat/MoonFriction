///|
#derive(@json.FromJson)
priv struct HistoryOptions {
  tables : Array[TraceTableOptions]
  relationships : Array[@core.TraceRelationship]
  watch : Array[@core.ReferenceWatch]
  groups : Array[String]
  history : Array[@core.VolumeSample]
  stable_keys : Bool
  min_history : Int32
  min_drop : Int32
  mad_multiplier : Int32
}

///|
#export_name("monitor_csv_json")
pub fn monitor_csv_json(session : CsvTraceInput, options : String) -> String {
  let config : HistoryOptions = @json.from_json(@json.parse(options)) catch {
    _ => return lookup_error("Invalid CSV history options")
  }
  let tables = match session.trace_inputs(config.tables) {
    Ok(tables) => tables
    Err(e) => return lookup_error(e)
  }
  match
    @core.monitor_csv_step(
      tables,
      config.relationships,
      config.groups,
      config.history,
      stable_keys=config.stable_keys,
      watch=config.watch,
      min_history=config.min_history,
      min_drop=config.min_drop,
      mad_multiplier=config.mad_multiplier,
    ) {
    Ok(report) => comparison_report(report.is_clean(), @json.to_json(report))
    Err(e) => lookup_error(e)
  }
}
