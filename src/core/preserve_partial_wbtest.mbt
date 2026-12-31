///|
test "preserve partial keeps local and UTC keys distinct and preserves geometry metadata" {
  let doc =
    #|{"resources":[{"name":"events","path":"./events.json","format":"json",
    #|"schema":{"fields":[{"name":"at","type":"datetime","format":"default"},
    #|{"name":"route","type":"geojson","format":"topojson"}],"primaryKey":"at"}}]}
  let stamp = "2024-02-29T12:30:00"
  let shape =
    #|{"type":"LineString","arcs":[-2147483648,2147483647],"properties":{"name":"A"}}
  let data = "[[\"" + stamp + "\"," + shape + "],[\"" + stamp + "Z\",null]]"
  let inputs : Array[TabularResourceInput] = [
    { name: "events", parts: [data], },
  ]
  let policy = ValidationPolicy::preserve_partial()
  let descriptor = policy.parse_mixed_descriptor(doc).unwrap()
  let warnings = ImportWarnings::new()
  let result = validate_mixed_package(descriptor, inputs, warnings~)
  assert_true(result.valid())
  assert_eq(result.tables[0].rows[0][0], TemporalValue(stamp))
  assert_eq(result.tables[0].rows[1][0], TemporalValue(stamp + "Z"))
  guard result.tables[0].rows[0][1] is StructuredValue(raw) else {
    fail("Missing geometry")
  }
  assert_eq(@json.parse(raw), @json.parse(shape))
  assert_eq(warnings.examples().map(w => (w.0.row, w.0.field, w.0.code)), [
    (1, "at", "datetime-no-zone"),
    (1, "route", "topojson-fragment"),
  ])
  let strict = parse_mixed_descriptor(doc).unwrap()
  assert_eq(
    validate_mixed_package(strict, inputs).errors
    .filter(e => e.code == "type")
    .map(e => e.field),
    ["at", "route"],
  )
  let duplicate = validate_mixed_package(descriptor, [
    { name: "events", parts: [data.replaced("00Z", "00.0")], },
  ])
  assert_eq(duplicate.errors.map(e => e.code), ["primary-key-duplicate"])
}

///|
test "preserve partial never enables import fallbacks for unrelated fields or bounds" {
  let policy = ValidationPolicy::preserve_partial()
  let doc =
    #|{"fields":[{"name":"d","type":"date"},{"name":"a","type":"date","format":"any"},
    #|{"name":"at","type":"datetime"},{"name":"route","type":"geojson","format":"topojson"}]}
  let schema = policy.parse_table_schema(doc).unwrap()
  let values = [
    [
      "2024-2-9", "01/02/2024", "2023-02-29T00:00:00", "{\"type\":\"LineString\",\"arcs\":[2147483648]}",
    ],
  ]
  let report = schema.validate("r", ["d", "a", "at", "route"], values)
  assert_eq(report.errors.map(e => e.field), ["d", "a", "at", "route"])
  for
    rejected in [
      doc.replaced("any", "%U"),
      doc.replaced("any", ImportAnyDate),
      doc.replaced(
        "\"datetime\"",
        "\"datetime\",\"format\":\"" + LocalIso + "\"",
      ),
      doc.replaced("topojson", TopoObject),
      doc.replaced(
        "\"date\"", "\"date\",\"constraints\":{\"minimum\":\"2024-2-9\"}",
      ),
    ] {
    assert_true(policy.parse_table_schema(rejected) is Err(_))
  }
}
