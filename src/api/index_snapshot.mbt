///|
pub struct SnapshotHandle {
  priv plan : @core.SnapshotPlan?
  priv errors : Array[@core.Diagnostic]
}

///|
#export_name("open_snapshot_plan")
pub fn open_snapshot_plan(
  text : String,
  target : String,
  columns : String,
) -> SnapshotHandle {
  let fields : Array[String] = @json.from_json(@json.parse(columns)) catch {
    _ => []
  }
  let result = match @core.parse_mixed_descriptor(text) {
    Err(errors) => Err(errors)
    Ok(d) => @core.SnapshotPlan::new(d, target, fields)
  }
  match result {
    Ok(plan) => { plan: Some(plan), errors: [], }
    Err(errors) => { plan: None, errors, }
  }
}

///|
#export_name("snapshot_plan_info")
pub fn snapshot_plan_info(handle : SnapshotHandle) -> String {
  match handle.plan {
    Some(p) =>
      (
        { "ok": true, "target": p.target, "sources": @json.to_json(p.sources) } :
        Json).stringify()
    None =>
      ({ "ok": false, "errors": @json.to_json(handle.errors) } : Json).stringify()
  }
}

///|
#export_name("open_snapshot_csv")
pub fn open_snapshot_csv(
  handle : SnapshotHandle,
  table : Int32,
  reference : Bool,
  offset : Int32,
  dialect : String,
  emit : (String, String, Int32, Int32, Int32) -> Unit,
  diagnose : (String, Int32, Int32) -> Unit,
) -> CsvSession {
  let p = handle.plan.unwrap()
  let r = p.resources[table]
  let session = new_csv_session(r.name, dialect)
  let header = r.fields.map(f => f.name)
  let missing = session.settings.missing_values(r.missing_values)
  let visit : (Array[String], Int32, Int32, Int32) -> Unit = (
    values,
    row,
    first,
    last,
  ) => {
    p.project(
      table,
      reference,
      values,
      missing,
      offset + row,
      (field, key) => emit(field, key, offset + row, first, last),
      e => diagnose(@json.to_json(e).stringify(), first, last),
    )
  }
  { ..session, header, visit: Some(visit), record_limit: 4194304, }
}
