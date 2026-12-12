///|
fn comparison_inputs(
  handles : Array[LookupCsv],
  options : Array[String],
) -> Result[(Array[@core.LookupTable], Array[Array[String]]), String] {
  let tables = []
  for handle in handles {
    match handle.value {
      Ok(table) => tables.push(table)
      Err(message) => return Err(message)
    }
  }
  let columns = []
  for option in options {
    let keys : Array[String] = @json.from_json(@json.parse(option)) catch {
      _ => return Err("Expected a JSON array of column names")
    }
    columns.push(keys)
  }
  Ok((tables, columns))
}

///|
fn comparison_report(clean : Bool, report : Json) -> String {
  ({ "ok": clean, "complete": true, "report": report } : Json).stringify()
}

///|
#export_name("compare_versions_json")
pub fn compare_versions_json(
  before : LookupCsv,
  after : LookupCsv,
  keys : String,
) -> String {
  let (tables, columns) = match comparison_inputs([before, after], [keys]) {
    Ok(input) => input
    Err(message) => return lookup_error(message)
  }
  match @core.compare_csv_versions(tables[0], tables[1], columns[0]) {
    Ok(report) => comparison_report(report.is_clean(), @json.to_json(report))
    Err(message) => lookup_error(message)
  }
}

///|
#export_name("reference_impact_json")
pub fn reference_impact_json(
  old_parent : LookupCsv,
  new_parent : LookupCsv,
  old_child : LookupCsv,
  new_child : LookupCsv,
  parent_key : String,
  child_key : String,
  references : String,
) -> String {
  let (tables, columns) = match
    comparison_inputs([old_parent, new_parent, old_child, new_child], [
      parent_key, child_key, references,
    ]) {
    Ok(input) => input
    Err(message) => return lookup_error(message)
  }
  match
    @core.compare_reference_impact(
      tables[0],
      tables[1],
      tables[2],
      tables[3],
      columns[0],
      columns[1],
      columns[2],
    ) {
    Ok(report) => comparison_report(report.is_clean(), @json.to_json(report))
    Err(message) => lookup_error(message)
  }
}

///|
#derive(@json.FromJson)
priv struct DiagnosisOptions {
  keys : Array[String]
  groups : Array[String]
  child_keys : Array[String]
  references : Array[String]
  min_loss : Int32
  min_percent : Int32
}

///|
#export_name("diagnose_versions_json")
pub fn diagnose_versions_json(
  before : LookupCsv,
  after : LookupCsv,
  old_child : LookupCsv,
  new_child : LookupCsv,
  options : String,
) -> String {
  let config : DiagnosisOptions = @json.from_json(@json.parse(options)) catch {
    _ => return lookup_error("Invalid CSV diagnosis options")
  }
  let linked = !config.child_keys.is_empty() || !config.references.is_empty()
  let handles = if linked {
    [before, after, old_child, new_child]
  } else {
    [before, after]
  }
  let (tables, _) = match comparison_inputs(handles, []) {
    Ok(input) => input
    Err(message) => return lookup_error(message)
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
    @core.diagnose_csv_versions(
      tables[0],
      tables[1],
      config.keys,
      config.groups,
      related?,
      min_loss=config.min_loss,
      min_percent=config.min_percent,
    ) {
    Ok(report) => {
      let payload = @json.to_json(report)
      // Keep "not requested" distinct from a completed check with no findings.
      if report.impact is None && payload is Object(fields) {
        fields["impact"] = Json::null()
      }
      comparison_report(report.is_clean(), payload)
    }
    Err(message) => lookup_error(message)
  }
}
