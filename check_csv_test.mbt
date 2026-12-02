///|
test "root import validates one in-memory CSV with the public core" {
  let schema =
    #|{"fields":[{"name":"sku","type":"string"}],"primaryKey":"sku"}
  assert_eq(@frictionless.check_csv(schema, "sku\n001\n1\n").length(), 0)
  let errors = @frictionless.check_csv(
    schema,
    "sku\n001\n001",
    resource="inventory",
  )
  assert_eq(errors.map(e => (e.resource, e.row, e.code)), [
    ("inventory", 2, "primary-key-duplicate"),
  ])
}

///|
test "root import reports invalid descriptors and malformed CSV separately" {
  let schema = "{\"fields\":[{\"name\":\"label\",\"type\":\"string\"}]}"
  let invalid = @frictionless.check_csv("{}", "label\nx", resource="labels")
  assert_true(invalid.length() > 0)
  assert_eq(invalid[0].resource, "labels")
  let errors = @frictionless.check_csv(schema, "label\n\"unfinished")
  assert_eq(errors.map(e => (e.resource, e.row, e.code)), [("table", 0, "csv")])
}

///|
test "explicit v2 composite uniqueness cannot pass as a v1 check" {
  let schema =
    #|{"$schema":"https://datapackage.org/profiles/2.0/tableschema.json","fields":[{"name":"trip_id"},{"name":"stop_sequence","type":"integer"}],"uniqueKeys":[["trip_id","stop_sequence"]]}
  let errors = @frictionless.check_csv(
    schema,
    "trip_id,stop_sequence\nA,1\nB,1\nA,1",
    resource="stops",
  )
  assert_eq(errors.map(error => (error.code, error.field, error.resource)), [
    ("unsupported", "$schema", "stops"),
  ])
}
