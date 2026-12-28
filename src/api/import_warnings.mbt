///|
/// Keep the old report shape for clean inputs and for strict validation.
/// Warning samples are independent of the error budget and exit code.
fn attach_warnings(
  report : Json,
  warnings : @core.ImportWarnings,
  render : (@core.Diagnostic, @core.ExternalLocation?) -> Json,
) -> Unit {
  guard warnings.count() > 0L && report is Object(fields) else { return }
  fields["warning_count"] = Json::number(warnings.count().to_double())
  if warnings.csv_recovery() is Some(summary) {
    fields["csvRecovery"] = summary
  }
  fields["warnings"] = Json::array(
    warnings
    .examples()
    .map(pair => {
      let item = render(pair.0, pair.1)
      // A batch header always has logical row zero, even in a later part.
      // Resolve the retained part instead of reusing the last header span.
      if pair.1 is Some(pos) &&
        warnings.csv_warning_path(pair.0.resource, pos.file) is Some(file) &&
        item is Object(entry) {
        entry["source"] = {
          "path": file,
          "startLine": pos.start_line,
          "endLine": pos.end_line,
        }
      }
      item
    }),
  )
}

///|
/// Translate file indexes only for the retained external warning samples.
pub fn with_disk_warnings(
  report : Json,
  plan : @core.ExternalPlan,
  paths : Array[String],
) -> Json {
  attach_warnings(report, plan.warnings, (e, origin) => {
    let item = @json.to_json(e)
    if origin is Some(pos) &&
      paths.get(pos.file) is Some(file) &&
      item is Object(fields) {
      fields["source"] = {
        "path": file,
        "startLine": pos.start_line,
        "endLine": pos.end_line,
      }
    }
    item
  })
  report
}

///|
#export_name("disk_plan_warnings")
pub fn disk_plan_warnings(handle : DiskPlan, paths : String) -> String {
  guard handle.plan is Some(plan) && plan.warnings.count() > 0L else {
    return "{}"
  }
  let files : Array[String] = @json.from_json(@json.parse(paths)) catch {
    _ => []
  }
  with_disk_warnings(Json::empty_object(), plan, files).stringify()
}
