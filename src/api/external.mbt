///|
/// Opaque JS handle keeps the resolved descriptor and projection plan together.
struct DiskPlan {
  plan : @core.ExternalPlan?
  errors : Array[@core.Diagnostic]
}

///|
#export_name("open_disk_plan")
pub fn open_disk_plan(text : String) -> DiskPlan {
  open_disk_plan_with_patterns(text, "strict", "")
}

///|
#export_name("open_frictionless_disk_plan")
pub fn open_frictionless_disk_plan(text : String) -> DiskPlan {
  open_disk_plan_with_patterns(text, "frictionless", "")
}

///|
#export_name("open_reference_disk_plan")
pub fn open_reference_disk_plan(text : String) -> DiskPlan {
  open_disk_plan_with_patterns(text, "reference", "")
}

///|
#export_name("open_disk_plan_with_patterns")
pub fn open_disk_plan_with_patterns(
  text : String,
  fields : String,
  patterns : String,
) -> DiskPlan {
  let policy = match host_policy(fields, patterns) {
    Err(error) => return { plan: None, errors: [error], }
    Ok(value) => value
  }
  let parsed = policy.parse_mixed_descriptor(text)
  let compiled = match parsed {
    Err(errors) => Err(errors)
    Ok(d) => @core.ExternalPlan::new(d, policy=policy.fields)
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
  guard handle.plan is Some(plan) else {
    let session = new_csv_session("", "{}")
    session.fatal = handle.errors
    return session
  }
  open_external_part(plan, index, file, offset, dialect, record_limit, emit, (
    id,
    e,
    first,
    last,
  ) => diagnose(id, @json.to_json(e).stringify(), first, last))
}

///|
/// Keep file offsets and rule semantics identical across both hosts.
pub fn open_external_part(
  plan : @core.ExternalPlan,
  index : Int32,
  file : Int32,
  offset : Int32,
  dialect : String,
  record_limit : Int32,
  emit : (String) -> Unit,
  diagnose : (Int32, @core.Diagnostic, Int32, Int32) -> Unit,
) -> CsvSession {
  guard index >= 0 &&
    index < plan.resources.length() &&
    file >= 0 &&
    offset >= 0 &&
    record_limit > 0 else {
    let session = new_csv_session("", "{}")
    session.error(
      "Invalid resource index, file, row offset or record limit",
      code="input",
    )
    return session
  }
  let r = plan.resources[index]
  let header = r.fields.map(f => f.name)
  let initial = new_csv_session(r.name, dialect)
  let session = if plan.reference_quotes {
    {
      ..initial,
      token_reader: Some(
        plan.reference_reader(index, file, offset, initial.settings),
      ),
    }
  } else {
    initial
  }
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
      diagnose(id, e, first, last)
    })
  }
  let s = session.settings
  // The tight delimiter scan is only valid for the standard quoting rules.
  // Header validation must see every column before the mask is installed.
  let disk_columns = if s.delimiter == "," &&
    s.dialect.quote_char == '"' &&
    s.double_quote &&
    !s.skip_space &&
    s.comment is None &&
    s.escape is None &&
    s.line_terminator is None &&
    session.token_reader is None {
    let mask = plan.needed_columns(index)
    if !s.header {
      session.select_external_columns(mask)
    }
    Some(mask)
  } else {
    None
  }
  { ..session, header, visit: Some(visit), record_limit, disk_columns, }
}

///|
fn CsvSession::select_external_columns(
  self : CsvSession,
  mask : Array[Bool],
) -> Unit {
  self.projected = Some({
    transient: true,
    selected: mask,
    projected_row: Array::make(mask.length(), ""),
  })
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
