///|
test "explicit official versions apply only to Data Package descriptors" {
  let base = "https://datapackage.org/profiles/"
  let schema = fn(url) {
    "{\"$schema\":\"" + url + "\",\"fields\":[{\"name\":\"id\"}]}"
  }
  for
    url in [
      base + "1.0/tableschema.json",
      "https://example.org/profiles/2.0/tableschema.json",
      base + "custom/tableschema.json",
      "https://json-schema.org/draft/2020-12/schema",
    ] {
    assert_true(parse_table_schema(schema(url)) is Ok(_))
  }
  for url in [base + "2.0/tableschema.json", base + "3.1/tableschema.json#"] {
    let errors = parse_table_schema(schema(url)).unwrap_err()
    assert_eq(errors.map(error => (error.code, error.field)), [
      ("unsupported", "$schema"),
    ])
  }
  // Inline data and extension metadata can contain arbitrary JSON objects.
  let data =
    #|{"resources":[{"name":"stops","data":[{"$schema":"https://datapackage.org/profiles/2.0/tableschema.json"}],"extra":{"$schema":"https://datapackage.org/profiles/2.0/tableschema.json"}}]}
  assert_true(parse_data_package(data) is Ok(_))
}

///|
test "all package paths reject unsupported root, resource and nested versions" {
  let base = "https://datapackage.org/profiles/2.0/"
  let fields : Json = [{ "name": "id" }]
  let schema : Json = { "fields": fields }
  let plain : Json = { "name": "stops", "path": "stops.csv", "schema": schema }
  let resource : Json = {
    "name": "stops",
    "path": "stops.csv",
    "schema": schema,
    "$schema": base + "dataresource.json",
  }
  let v2_schema : Json = {
    "fields": fields,
    "$schema": base + "tableschema.json",
  }
  let inline : Json = {
    "name": "stops",
    "path": "stops.csv",
    "schema": v2_schema,
  }
  let dialect : Json = {
    "name": "stops",
    "path": "stops.csv",
    "schema": schema,
    "dialect": { "$schema": base + "tabledialect.json" },
  }
  let cases : Array[(Json, String, String)] = [
    (
      { "resources": [plain], "$schema": base + "datapackage.json" },
      "",
      "$schema",
    ),
    ({ "resources": [resource] }, "stops", "$schema"),
    ({ "resources": [inline] }, "stops", "schema.$schema"),
    ({ "resources": [dialect] }, "stops", "dialect.$schema"),
  ]
  for (doc, owner, field) in cases {
    let raw = doc.stringify()
    for
      errors in [
        parse_descriptor(raw).unwrap_err(),
        parse_mixed_descriptor(raw).unwrap_err(),
        parse_data_package(raw).unwrap_err(),
      ] {
      assert_eq(errors.map(e => (e.code, e.resource, e.field)), [
        ("unsupported", owner, field),
      ])
    }
  }
  let external =
    #|{"resources":[{"name":"stops","path":"stops.csv","schema":"schema.json"}]}
  let errors = parse_profiled_mixed_descriptor(
    external,
    Map([]),
    Map([("schema.json", v2_schema)]),
  ).unwrap_err()
  assert_eq(errors.map(e => (e.code, e.resource, e.field)), [
    ("unsupported", "stops", "schema.$schema"),
  ])
}
