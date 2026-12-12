///|
#export_name("create_csv_manifest_json")
pub fn create_csv_manifest_json(
  file : LookupCsv,
  keys : String,
  groups : String,
  producer : Bool,
) -> String {
  let (tables, columns) = match comparison_inputs([file], [keys, groups]) {
    Ok(input) => input
    Err(e) => return lookup_error(e)
  }
  match @core.manifest_snapshot(tables[0], columns[0], columns[1], producer) {
    Ok(s) => comparison_report(true, @json.to_json(s))
    Err(e) => lookup_error(e)
  }
}

///|
#export_name("verify_csv_manifest_json")
pub fn verify_csv_manifest_json(expected : String, received : String) -> String {
  let source : @core.ManifestSnapshot = @json.from_json(@json.parse(expected)) catch {
    _ => return lookup_error("Invalid producer manifest snapshot")
  }
  let destination : @core.ManifestSnapshot = @json.from_json(
    @json.parse(received),
  ) catch {
    _ => return lookup_error("Invalid received snapshot")
  }
  match @core.verify_csv_manifest(source, destination) {
    Ok(report) => comparison_report(report.is_clean(), @json.to_json(report))
    Err(e) => lookup_error(e)
  }
}
