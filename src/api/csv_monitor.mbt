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
    @core.inspect_csv_delivery(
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
    Ok(detail) =>
      (
        {
          "ok": detail.step.is_clean(),
          "complete": true,
          "report": @json.to_json(detail.step),
          "moved_keys": detail.moved_keys,
          "all_keys_missing_groups": detail.all_keys_missing_groups,
        } : Json).stringify()
    Err(e) => lookup_error(e)
  }
}

///|
/// Avoid constructing JSON for healthy groups in high-cardinality streams.
#export_name("monitor_volume_window")
pub fn monitor_volume_window(
  previous : FixedArray[Int32],
  observed : Int32,
  min_drop : Int32,
  mad_multiplier : Int32,
  include_healthy : Bool,
) -> String {
  match
    @core.review_volume_window(
      previous.iter().collect(),
      observed,
      min_drop~,
      mad_multiplier~,
    ) {
    Err(_) => "invalid"
    Ok(score) =>
      if score.alert || include_healthy {
        @json.to_json(score).stringify()
      } else {
        ""
      }
  }
}

///|
#export_name("monitor_loss_reason")
pub fn monitor_loss_reason(before : Int32, after : Int32) -> String {
  let balance : @core.CsvGroupBalance = {
    group: [],
    old_count: before,
    new_count: after,
    missing: 0,
    added: 0,
    moved_out: 0,
    moved_in: 0,
    conflict_old: 0,
    conflict_new: 0,
  }
  balance.loss_reason()
}
