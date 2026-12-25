///|
fn parse_event_rule(options : String) -> Result[@core.EventAuditRule, String] {
  let json = match parse_control_json(options) {
    Ok(value) => value
    Err(reason) => return Err(reason)
  }
  let rule : @core.EventAuditRule = @json.from_json(json) catch {
    _ => return Err("Invalid event audit rule")
  }
  Ok(rule)
}

///|
#export_name("audit_event_totals_json")
pub fn audit_event_totals_json(
  master : LookupCsv,
  detail : LookupCsv,
  options : String,
) -> String {
  let rule = match parse_event_rule(options) {
    Ok(rule) => rule
    Err(e) => return lookup_error(e)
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

///|
#export_name("compare_event_audits_json")
pub fn compare_event_audits_json(
  previous_master : LookupCsv,
  previous_detail : LookupCsv,
  master : LookupCsv,
  detail : LookupCsv,
  options : String,
  require_coverage : Bool,
) -> String {
  let rule = match parse_event_rule(options) {
    Ok(rule) => rule
    Err(e) => return lookup_error(e)
  }
  let (tables, _) = match
    comparison_inputs([previous_master, previous_detail, master, detail], []) {
    Ok(input) => input
    Err(e) => return lookup_error(e)
  }
  match
    @core.compare_event_audits(
      tables[0],
      tables[1],
      tables[2],
      tables[3],
      rule,
      require_coverage~,
    ) {
    Ok(report) => comparison_report(report.is_clean(), @json.to_json(report))
    Err(e) => lookup_error(e)
  }
}
