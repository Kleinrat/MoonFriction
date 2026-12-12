///|
/// Feed only projected identifiers. The caller may reuse the array between rows.
fn main {
  let check = @core.LookupAccumulator::new(2, max_examples=1).unwrap()
  let key = ["east", "001"]
  check.feed(key, master=true, start_line=2, end_line=2).unwrap()
  check.feed(key, master=false, start_line=2, end_line=3).unwrap()
  key[1] = "1"
  check.feed(key, master=false, start_line=4, end_line=4).unwrap()
  let report = check.finish().unwrap()
  let missing = report.missing_reference.examples[0]
  println(
    "Matched: \{report.matched}, missing: \{report.missing_reference.count}",
  )
  println("Detail line \{missing.lines.0}: \{missing.key[0]}/\{missing.key[1]}")
}
