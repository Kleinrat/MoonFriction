///|
fn main {
  let start = match @env.args()[1:] {
    [] => 3
    ["--expect-start", n] => @string.parse_int(n) catch { _ => 0 }
    _ => 0
  }
  if start < 1 {
    eprintln("usage: audit [--expect-start POSITIVE_LINE]")
    @env.exit(2)
  }
  let report = @audit.run_conformance(expected_start=start)
  println(@json.to_json(report).stringify())
  if !report.failures.is_empty() {
    @env.exit(1)
  }
}
