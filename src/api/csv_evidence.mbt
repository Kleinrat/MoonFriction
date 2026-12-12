///|
#derive(@json.FromJson)
priv struct EvidenceOptions {
  keys : Array[String]
  identity : Array[String]
  approvals : Array[@core.CsvEvidenceApproval]
  child_keys : Array[String]
  references : Array[String]
}

///|
/// As in diagnose_versions_json, use empty child_keys and references when
/// the caller does not have two child deliveries.
#export_name("csv_evidence_json")
pub fn csv_evidence_json(
  before : LookupCsv,
  after : LookupCsv,
  old_child : LookupCsv,
  new_child : LookupCsv,
  options : String,
) -> String {
  let raw = @json.parse(options) catch {
    _ => return lookup_error("Invalid CSV evidence JSON")
  }
  let config : EvidenceOptions = @json.from_json(raw) catch {
    _ => return lookup_error("Invalid CSV evidence options")
  }
  // The decoder verifies required fields. Reject extras as well, especially
  // an unrecognized approval flag that could reverse the caller's intent.
  guard raw is Object(fields) &&
    fields.length() == 5 &&
    fields.get("approvals") is Some(Array(items)) &&
    items.all(v => v is Object(a) && a.length() == 5) else {
    return lookup_error("Unexpected CSV evidence or approval field")
  }
  let linked = !config.child_keys.is_empty() || !config.references.is_empty()
  let handles = if linked {
    [before, after, old_child, new_child]
  } else {
    [before, after]
  }
  let (tables, _) = match comparison_inputs(handles, []) {
    Ok(input) => input
    Err(e) => return lookup_error(e)
  }
  let related : @core.CsvDependents? = if linked {
    Some({
      before: tables[2],
      after: tables[3],
      keys: config.child_keys,
      references: config.references,
    })
  } else {
    None
  }
  match
    @core.analyze_csv_evidence(
      tables[0],
      tables[1],
      config.keys,
      config.identity,
      config.approvals,
      related?,
    ) {
    Ok(report) => {
      let payload = @json.to_json(report)
      if report.impact is None && payload is Object(fields) {
        fields["impact"] = Json::null()
      }
      comparison_report(report.is_clean(), payload)
    }
    Err(e) => lookup_error(e)
  }
}
