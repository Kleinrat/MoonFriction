///|
/// One compact fact vector per delivery, independent of example limits.
#export_name("monitor_causes_json")
pub fn monitor_causes_json(input : String) -> String {
  let facts : @core.MonitorCauseFacts = @json.from_json(@json.parse(input)) catch {
    _ => return lookup_error("Invalid monitor cause facts")
  }
  match @core.explain_monitor_causes(facts) {
    Err(message) => lookup_error(message)
    Ok(review) =>
      comparison_report(facts.active_count == 0, @json.to_json(review))
  }
}
