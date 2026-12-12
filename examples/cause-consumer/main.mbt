///|
/// A genuine earlier snapshot is available even before the volume window fills.
fn main {
  let before = @core.LookupTable::from_csv(
    "prior.csv", "id,zone\n01,A\n02,A\n03,B",
  ).unwrap()
  let after = @core.LookupTable::from_csv(
    "current.csv", "id,zone\n04,A\n05,A\n03,B",
  ).unwrap()
  let delivery = @core.inspect_csv_delivery(
    [{ name: "items", before, after, keys: ["id"], }],
    [],
    ["zone"],
    [],
  ).unwrap()
  let review = delivery.explain(has_baseline=true).unwrap()
  for finding in review.findings {
    println(finding.pattern + " " + finding.observation)
    if finding.hypothesis is Some(lead) {
      println(lead)
    }
    println(finding.next_check)
  }
}
