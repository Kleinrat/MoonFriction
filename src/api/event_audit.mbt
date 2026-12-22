///|
#export_name("audit_event_totals_json")
pub fn audit_event_totals_json(
  master : LookupCsv,
  detail : LookupCsv,
  options : String,
) -> String {
  let json = match parse_control_json(options) {
    Ok(value) => value
    Err(reason) => return lookup_error(reason)
  }
  let rule : @core.EventAuditRule = @json.from_json(json) catch {
    _ => return lookup_error("Invalid event audit rule")
  }
  let (tables, _) = match comparison_inputs([master, detail], []) {
    Ok(input) => input
    Err(e) => return lookup_error(e)
  }
  match @core.audit_event_totals(tables[0], tables[1], rule) {
    Ok(report) => comparison_report(report.is_clean(), @json.to_json(report))
    Err(e) => lookup_error(e)
  }
}
