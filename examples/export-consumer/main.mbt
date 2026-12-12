///|
/// Run from the repository: moon run examples/export-consumer --target js
/// The input rows here stand in for projected rows from a CSV reader.
/// Always feed master rows first; line spans include embedded line breaks.
fn feed_example(check : @core.LookupAccumulator) -> @core.LookupReport {
  check.feed(["east", "001"], master=true, start_line=2, end_line=3).unwrap()
  check.feed(["west", "007"], master=true, start_line=4, end_line=4).unwrap()
  check.feed(["east", "001"], master=false, start_line=2, end_line=2).unwrap()
  check.feed(["east", "1"], master=false, start_line=3, end_line=4).unwrap()
  check.finish().unwrap()
}

///|
fn main {
  // These private in-memory sinks make the small example easy to run.
  // With large inputs, write each chunk to a temporary file instead.
  // On any read/feed/finish failure discard that file; publish only on success.
  let csv = StringBuilder()
  let csv_check = @core.LookupAccumulator::csv_writer(2, chunk => {
    csv.write_string(chunk)
  }).unwrap()
  let csv_report = feed_example(csv_check)
  let sarif = StringBuilder()
  let sarif_check = @core.LookupAccumulator::sarif_writer(
    2,
    chunk => sarif.write_string(chunk),
    master_uri="data/master.csv",
    detail_uri="data/detail.csv",
  ).unwrap()
  let sarif_report = feed_example(sarif_check)

  // Both complete documents are now available via csv.to_string() and
  // sarif.to_string(); the verdict can be false even when export succeeds.
  println("CSV clean: \{csv_report.is_clean()}")
  println("SARIF clean: \{sarif_report.is_clean()}")
  println(
    "Missing details: \{csv_report.missing_reference.count}, unused masters: \{csv_report.unused_master_keys.count}",
  )
  println(
    "Retained CSV examples: \{csv_report.missing_reference.examples.length()}",
  )
  println("CSV includes raw key: \{csv.to_string().contains("east")}")
  println("SARIF includes raw key: \{sarif.to_string().contains("east")}")
}
