///|
/// Opaque JS handle keeps the resolved descriptor and projection plan together.
pub struct DiskPlan {
  priv plan : @core.ExternalPlan?
  priv errors : Array[@core.Diagnostic]
}

///|
#export_name("open_disk_plan")
pub fn open_disk_plan(text : String) -> DiskPlan {
  let parsed = @core.parse_mixed_descriptor(text)
  let compiled = match parsed {
    Err(errors) => Err(errors)
    Ok(d) => @core.ExternalPlan::new(d)
  }
  match compiled {
    Ok(plan) => { plan: Some(plan), errors: [], }
    Err(errors) => { plan: None, errors, }
  }
}

///|
#export_name("disk_plan_info")
pub fn disk_plan_info(handle : DiskPlan) -> String {
  match handle.plan {
    None =>
      ({ "ok": false, "errors": @json.to_json(handle.errors) } : Json).stringify()
    Some(plan) =>
      ({ "ok": true, "rules": @json.to_json(plan.rules) } : Json).stringify()
  }
}

///|
#export_name("open_disk_csv")
pub fn open_disk_csv(
  handle : DiskPlan,
  index : Int32,
  file : Int32,
  offset : Int32,
  dialect : String,
  record_limit : Int32,
  emit : (String) -> Unit,
  diagnose : (Int32, String, Int32, Int32) -> Unit,
) -> CsvSession {
  let plan = handle.plan.unwrap()
  let r = plan.resources[index]
  let header = r.fields.map(f => f.name)
  let session = new_csv_session(r.name, dialect)
  let missing = session.settings.missing_values(r.missing_values)
  let visit : (Array[String], Int32, Int32, Int32) -> Unit = (
    fields,
    local_row,
    first,
    last,
  ) => {
    let row = offset + local_row
    let location : @core.ExternalLocation = {
      row,
      file,
      start_line: first,
      end_line: last,
    }
    plan.feed(index, fields, missing, location, emit, (id, e) => {
      diagnose(id, @json.to_json(e).stringify(), first, last)
    })
  }
  { ..session, header, visit: Some(visit), record_limit, }
}

///|
#export_name("new_disk_run")
pub fn new_disk_run() -> @core.ExternalRun {
  @core.ExternalRun::new()
}

///|
#export_name("add_disk_line")
pub fn add_disk_line(run : @core.ExternalRun, line : String) -> Unit {
  run.add(line)
}

///|
#export_name("flush_disk_run")
pub fn flush_disk_run(
  run : @core.ExternalRun,
  write : (String) -> Unit,
) -> Unit {
  run.flush(write)
}

///|
#export_name("merge_disk_runs")
pub fn merge_disk_runs(
  count : Int32,
  read : (Int32) -> String,
  write : (String) -> Unit,
) -> Unit {
  @core.merge_external_runs(count, read, write)
}

///|
#export_name("new_disk_cursor")
pub fn new_disk_cursor() -> @core.ExternalKeyCursor {
  @core.ExternalKeyCursor::new()
}

///|
#export_name("scan_disk_line")
pub fn scan_disk_line(
  cursor : @core.ExternalKeyCursor,
  line : String,
  emit : (Int32, String, String) -> Unit,
) -> Unit {
  cursor.feed(line, (rule, loc, first) => {
    emit(
      rule,
      @json.to_json(loc).stringify(),
      first.map(v => @json.to_json(v).stringify()).unwrap_or(""),
    )
  })
}

///|
#export_name("sort_disk_block")
pub fn sort_disk_block(
  block : String,
  count : Int32,
  end_at : (Int32) -> Int32,
  write : (String) -> Unit,
) -> String {
  match @core.sort_external_block(block, count, end_at, write) {
    Ok(_) => ""
    Err(message) => message
  }
}
