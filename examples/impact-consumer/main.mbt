///|
fn main {
  let before = @core.parse_table_schema(
    #|{"fields":[{"name":"status","constraints":{"enum":["draft","paid"]}}]}
  ).unwrap()
  let after = @core.parse_table_schema(
    #|{"fields":[{"name":"status","constraints":{"enum":["sent","paid"]}}]}
  ).unwrap()
  let impact = @core.SchemaImpact::new("orders",before,after,["status"]).unwrap()
  for status in ["draft","sent","paid"] {
    impact.feed([status])
  }
  let result = impact.finish()
  println("new failures: \{result.newly_invalid}, recoveries: \{result.newly_valid}")
  println("first affected row: \{result.regressions[0].diagnostic.row}")
}
