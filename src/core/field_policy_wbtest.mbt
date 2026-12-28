///|
test "Frictionless 5 keeps naive ISO datetimes separate from UTC keys" {
  let doc =
    #|{"fields":[{"name":"t","type":"datetime","constraints":{"unique":true,"required":true}}]}
  let stamp = "2014-01-01T06:00:00"
  let strict = parse_table_schema(doc).unwrap()
  let reader = FieldPolicy::Frictionless5.parse_table_schema(doc).unwrap()
  let values = [
    [stamp],
    [stamp + "Z"],
    ["2014-01-01T07:00:00+01:00"],
    [stamp + ".0"],
    [""],
    ["2014-02-29T12:00:00"],
    ["10th Jan 1969 9 am"],
  ]
  let result = reader.validate("events", ["t"], values)
  assert_eq(result.errors.map(e => (e.row, e.code)), [
    (3, "unique"),
    (4, "unique"),
    (5, "required"),
    (6, "type"),
    (7, "type"),
  ])
  assert_eq(result.table.rows[0], [TemporalValue(stamp)])
  assert_eq(result.table.rows[1], [TemporalValue(stamp + "Z")])
  let issue = strict.validate("events", ["t"], [[stamp]]).errors[0]
  assert_true(issue.message.contains("Missing datetime zone"))
  assert_eq(diff_table_schemas(strict, reader).map(c => c.rule), ["format"])
  let agreed =
    #|{"fields":[{"name":"t","type":"datetime","x-moonfriction-temporal":"assume-utc"}]}
  let explicit = FieldPolicy::Frictionless5.parse_table_schema(agreed).unwrap()
  assert_eq(explicit.validate("events", ["t"], [[stamp]]).table.rows[0], [
    TemporalValue(stamp + "Z"),
  ])
}

///|
test "Frictionless 5 uses the same format for bounds and enum entries in CSV and JSON" {
  let text =
    #|{"fields":[{"name":"t","type":"datetime","format":"default","constraints":{
    #|"minimum":"2024-01-02T00:00:00","enum":["2024-01-02T00:00:00"]}},
    #|{"name":"route","type":"geojson","format":"topojson","constraints":{
    #|"enum":[{"type":"LineString","arcs":[42]}]}}]}
  let shape =
    #|{"type":"LineString","arcs":[42]}
  let stamp = "2024-01-02T00:00:00"
  assert_true(parse_table_schema(text) is Err(_))
  let reader = FieldPolicy::Frictionless5.parse_table_schema(text).unwrap()
  let report = reader.validate("events", ["t", "route"], [
    [stamp, shape],
    [stamp + "Z", shape],
    [stamp, shape.replaced("42", "-43")],
  ])
  assert_eq(report.errors.map(e => (e.row, e.code)), [
    (2, "enum"),
    (2, "minimum"),
    (3, "enum"),
  ])
  let ambiguous =
    #|{"type":"Topology","type":"LineString","arcs":[42]}
  assert_eq(
    reader.validate("events", ["t", "route"], [[stamp, ambiguous]]).errors.map(e => {
      e.code
    }),
    ["type"],
  )
  let raw =
    #|[["2024-01-02T00:00:00",{"arcs":[42.0],"type":"LineString"}],["2024-01-02T00:00:00",{"type":"LineString","arcs":[42.00000000000000001]}]]
  let json = reader.validate_json(
    "events",
    input_from_json("events", raw).unwrap(),
  )
  assert_eq(json.table.rows[0], report.table.rows[0])
  assert_eq(json.errors.map(e => (e.row, e.code)), [(2, "type")])
  assert_true(
    FieldPolicy::Frictionless5.parse_table_schema(
      text.replaced("[42]", "[42.01]"),
    )
    is Err(_),
  )
}

///|
test "Frictionless 5 keeps descriptor policy under caller control" {
  let doc =
    #|{"resources":[{"name":"a","path":"a.csv","schema":{"fields":[{"name":"t","type":"datetime"}],"primaryKey":"t"}},
    #|{"name":"b","path":"b.csv","schema":{"fields":[{"name":"t","type":"datetime"}],
    #|"foreignKeys":[{"fields":"t","reference":{"resource":"a","fields":"t"}}]}}]}
  let d = FieldPolicy::Frictionless5.parse_descriptor(doc).unwrap()
  assert_eq(d.original, @json.parse(doc))
  let input : Array[InputTable] = [
    { name: "a", header: ["t"], rows: [["2014-01-01T06:00:00"]], },
    {
      name: "b",
      header: ["t"],
      rows: [["2014-01-01T06:00:00"], ["2014-01-01T06:00:00Z"]],
    },
  ]
  let warnings = ImportWarnings::new()
  assert_eq(
    validate_package(d, input, warnings~).errors.map(e => (e.row, e.code)),
    [(2, "foreign-key")],
  )
  assert_eq(warnings.examples().map(w => (w.0.resource, w.0.row)), [
    ("a", 1),
    ("b", 1),
  ])
  let strict = parse_descriptor(doc).unwrap()
  assert_eq(validate_package(strict, input).errors.map(e => e.code), [
    "type", "type",
  ])
  for policy in [FieldPolicy::StrictV1, FieldPolicy::Frictionless5] {
    for
      (kind, fmt) in [
        ("geojson", "x-moonfriction-topo-object"),
        ("datetime", "x-moonfriction-local-iso"),
      ] {
      let schema : Json = {
        "fields": [{ "name": "t", "type": kind, "format": fmt }],
      }
      assert_true(policy.parse_table_schema(schema.stringify()) is Err(_))
    }
  }
}

///|
test "Frictionless 5 accepts inline and referenced schema without weakening profiles" {
  let inline =
    #|{"profile":"tabular-data-package","resources":[{"name":"a","path":"a.csv","profile":"tabular-data-resource",
    #|"schema":{"fields":[{"name":"t","type":"datetime","constraints":{"minimum":"2024-01-01T00:00:00"}}]}}]}
  let refs =
    #|{"resources":[{"name":"a","path":"a.csv","schema":"a.json"}]}
  let policy = FieldPolicy::Frictionless5
  assert_true(parse_data_package(inline) is Err(_))
  let parsed = policy.parse_data_package(inline).unwrap()
  let docs = Map([("a.json", prop(parsed.resources[0].metadata, "schema"))])
  let tables = policy
    .parse_profiled_mixed_descriptor(refs, Map([]), docs)
    .unwrap()
  for d in [policy.parse_mixed_descriptor(inline).unwrap(), tables] {
    let result = validate_mixed_package(d, [
      { name: "a", parts: ["t\n2024-01-01T00:00:00\n2023-12-31T23:59:59\n"], },
    ])
    assert_eq(result.errors.map(e => (e.row, e.code)), [(2, "minimum")])
  }
  assert_true(
    policy.parse_mixed_descriptor(inline.replaced("a.csv", "../a.csv"))
    is Err(_),
  )
  assert_true(
    policy.parse_mixed_descriptor(
      inline.replaced("tabular-data-resource", "unknown-profile"),
    )
    is Err(_),
  )
}

///|
test "only successful fallback casts warn, with a bounded sample independent of the error count" {
  let doc =
    #|{"fields":[{"name":"t","type":"datetime"},{"name":"utc","type":"datetime","x-moonfriction-temporal":"assume-utc"}]}
  let reader = FieldPolicy::Frictionless5.parse_table_schema(doc).unwrap()
  let stamp = "2014-01-01T06:00:00"
  let warnings = ImportWarnings::new()
  let raw =
    #|[[null,null],["2014-01-01T06:00:00Z","2014-01-01T06:00:00"],["2014-01-01T06:00:00",null],["2014-02-29T06:00:00",null]]
  let result = reader.validate_json(
    "events",
    input_from_json("events", raw).unwrap(),
    warnings~,
  )
  assert_eq(result.errors.map(e => (e.row, e.code)), [(4, "type")])
  assert_eq(warnings.count(), 1L)
  assert_eq(warnings.examples().map(w => (w.0.code, w.0.row, w.0.field)), [
    ("datetime-no-zone", 3, "t"),
  ])
  let csv = reader.validate(
    "events",
    ["t", "utc"],
    Array::make(150, [stamp, stamp]),
    warnings~,
  )
  assert_true(csv.errors.is_empty())
  assert_eq(warnings.count(), 151L)
  assert_eq(warnings.examples().length(), 100)
  assert_eq(warnings.examples()[99].0.row, 99)
}
