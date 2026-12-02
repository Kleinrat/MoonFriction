///|
fn main {
  let schema =
    #|{"fields":[{"name":"sku","type":"string"}],"primaryKey":"sku"}
  let csv = "sku\n001\n1\n001\n"
  for error in @frictionless.check_csv(schema, csv, resource="stock") {
    println(
      "\{error.resource} row \{error.row}: \{error.field} (\{error.code})",
    )
  }
}
