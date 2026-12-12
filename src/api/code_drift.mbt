///|
#export_name("start_code_audit")
pub fn start_code_audit(limit : Int32) -> Result[@core.CodeAudit, String] {
  @core.CodeAudit::new(max_examples=limit)
}

///|
#export_name("feed_code_audit")
pub fn feed_code_audit(
  handle : Result[@core.CodeAudit, String],
  stage : Int32,
  code : String,
  owner : String,
  first : Int32,
  last : Int32,
) -> String {
  let audit = match handle {
    Err(e) => return e
    Ok(a) => a
  }
  let result = match stage {
    0 | 1 =>
      audit.assign(
        code,
        owner,
        after=stage == 1,
        start_line=first,
        end_line=last,
      )
    2 => audit.reference(code, owner, start_line=first, end_line=last)
    _ => Err("Unexpected code audit input")
  }
  match result {
    Err(e) => e
    Ok(_) => ""
  }
}

///|
#export_name("finish_code_audit")
pub fn finish_code_audit(handle : Result[@core.CodeAudit, String]) -> String {
  match handle {
    Err(e) => lookup_error(e)
    Ok(audit) =>
      match audit.finish() {
        Err(e) => lookup_error(e)
        Ok(report) =>
          comparison_report(report.is_clean(), @json.to_json(report))
      }
  }
}
