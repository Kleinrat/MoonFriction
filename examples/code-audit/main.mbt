///|
/// One historical flight refers to the old owner of the code IST.
fn main {
  let audit = @core.CodeAudit::new().unwrap()
  audit.assign("IST", "1701", after=false, start_line=2, end_line=2).unwrap()
  audit.assign("IST", "13696", after=true, start_line=3, end_line=3).unwrap()
  audit.reference("IST", "1701", start_line=2, end_line=2).unwrap()
  let change = audit.finish().unwrap().changes[0]
  println("\{change.code}: \{change.before} -> \{change.after}")
  println("Old owner referenced: \{change.previous}")
}
