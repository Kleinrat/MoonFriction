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
  for
    policy in [
      FieldPolicy::StrictV1,
      FieldPolicy::Frictionless5,
      FieldPolicy::Reference5,
    ] {
    for
      (kind, fmt) in [
        ("geojson", "x-moonfriction-topo-object"),
        ("datetime", "x-moonfriction-local-iso"),
        ("date", "x-moonfriction-import-date"),
        ("date", "x-moonfriction-import-any-date"),
        ("year", "x-moonfriction-reference-year"),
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

///|
test "import warnings distinguish unpadded dates and actual month-first ties" {
  let doc =
    #|{"fields":[{"name":"d","type":"date"},{"name":"a","type":"date","format":"any"}]}
  let rows = [
    ["2024-2-9", "01/02/2024"],
    ["2024-2-29", "29/02/2024"],
    ["2024-02-9", "02/29/2024"],
    ["2024-02-29", "11/11/2024"],
    ["2023-2-29", "02/29/2023"],
    ["2024-02-30", "31/04/2024"],
    ["2024-13-1", "13.13.2024"],
    ["0000-1-1", "00/01/2024"],
    ["2024/1/2", "31.12.2024"],
    ["", ""],
  ]
  let strict = parse_table_schema(doc).unwrap()
  assert_eq(
    strict.validate("t", ["d", "a"], [rows[0]]).errors.map(e => e.field),
    ["d", "a"],
  )
  for policy in [FieldPolicy::Frictionless5, FieldPolicy::Reference5] {
    let reader = policy.parse_table_schema(doc).unwrap()
    let warnings = ImportWarnings::new()
    let result = reader.validate("t", ["d", "a"], rows, warnings~)
    assert_eq(result.errors.map(e => (e.row, e.field)), [
      (5, "d"),
      (5, "a"),
      (6, "d"),
      (6, "a"),
      (7, "d"),
      (7, "a"),
      (8, "d"),
      (8, "a"),
      (9, "d"),
    ])
    assert_eq(result.table.rows[0], [
      TemporalValue("2024-02-09"),
      TemporalValue("2024-01-02"),
    ])
    assert_eq(result.table.rows[1], [
      TemporalValue("2024-02-29"),
      TemporalValue("2024-02-29"),
    ])
    assert_eq(result.table.rows[2][1], TemporalValue("2024-02-29"))
    assert_eq(warnings.examples().map(w => (w.0.row, w.0.field, w.0.code)), [
      (1, "d", "date-unpadded"),
      (1, "a", "date-ambiguous"),
      (2, "d", "date-unpadded"),
      (3, "d", "date-unpadded"),
    ])
    assert_eq(
      reader.validate("t", ["d", "a"], rows).table.rows,
      result.table.rows,
    )
  }
}

///|
test "explicit date policies and patterns override automatic imports without warnings" {
  let doc =
    #|{"fields":[{"name":"u","type":"date","x-moonfriction-temporal":"unpadded"},
    #|{"name":"us","type":"date","format":"any","x-moonfriction-temporal":"month-first"},
    #|{"name":"eu","type":"date","format":"any","x-moonfriction-temporal":"day-first"},
    #|{"name":"custom","type":"date","format":"%Y年%m月%d日"}]}
  for policy in [FieldPolicy::Frictionless5, FieldPolicy::Reference5] {
    let reader = policy.parse_table_schema(doc).unwrap()
    let warnings = ImportWarnings::new()
    let report = reader.validate(
      "t",
      ["u", "us", "eu", "custom"],
      [
        ["2024-1-2", "01/02/2024", "01/02/2024", "2024年02月29日"],
        ["", "", "", "2023年02月29日"],
        ["", "", "", "2024-2-29"],
      ],
      warnings~,
    )
    assert_eq(report.table.rows[0], [
      TemporalValue("2024-01-02"),
      TemporalValue("2024-01-02"),
      TemporalValue("2024-02-01"),
      TemporalValue("2024-02-29"),
    ])
    assert_eq(report.errors.map(e => (e.row, e.code)), [
      (2, "type"),
      (3, "type"),
    ])
    assert_eq(warnings.count(), 0L)
  }
}

///|
test "date imports use consistent JSON bounds, enums, equality and missing markers" {
  let doc =
    #|{"fields":[{"name":"d","type":"date","constraints":{"minimum":"2024-1-2","unique":true}},
    #|{"name":"a","type":"date","format":"any","constraints":{"maximum":"01/02/2024","enum":["01/02/2024"],"required":true}}],
    #|"missingValues":["01/03/2024"]}
  let raw =
    #|[["2024-1-2","01/02/2024"],["2024-01-02","2024-01-02"],["2024-1-1","2024-02-01"],[null,"01/03/2024"]]
  for policy in [FieldPolicy::Frictionless5, FieldPolicy::Reference5] {
    let reader = policy.parse_table_schema(doc).unwrap()
    let warnings = ImportWarnings::new()
    let report = reader.validate_json(
      "t",
      input_from_json("t", raw).unwrap(),
      warnings~,
    )
    assert_eq(report.table.rows[0], report.table.rows[1])
    assert_eq(report.errors.map(e => (e.row, e.code)), [
      (2, "unique"),
      (3, "minimum"),
      (3, "enum"),
      (3, "maximum"),
      (4, "required"),
    ])
    assert_eq(warnings.examples().map(w => (w.0.row, w.0.code)), [
      (1, "date-unpadded"),
      (1, "date-ambiguous"),
      (3, "date-unpadded"),
    ])
    assert_true(
      policy.parse_table_schema(doc.replaced("2024-1-2", "2023-2-29")) is Err(_),
    )
    assert_true(
      policy.parse_table_schema(doc.replaced("01/02/2024", "31/04/2024"))
      is Err(_),
    )
  }
}

///|
test "external date import preserves source positions and canonical duplicate keys" {
  let doc =
    #|{"resources":[{"name":"events","path":"./data/events.csv","schema":{
    #|"fields":[{"name":"d","type":"date"},{"name":"a","type":"date","format":"any"}],
    #|"primaryKey":["d","a"]}}]}
  let descriptor = FieldPolicy::Frictionless5
    .parse_mixed_descriptor(doc)
    .unwrap()
  let plan = ExternalPlan::new(descriptor).unwrap()
  let run = ExternalRun::new()
  let errors = []
  let rows = [["2024-1-2", "01/02/2024"], ["2024-01-02", "2024-01-02"]]
  for i, cells in rows {
    let location : ExternalLocation = {
      row: i + 1,
      file: 0,
      start_line: i + 2,
      end_line: i + 2,
    }
    plan.feed(0, cells, [], location, s => run.add(s), (_, e) => errors.push(e))
  }
  assert_true(errors.is_empty())
  assert_eq(
    plan.warnings.examples().map(w => (w.0.code, w.1.unwrap().start_line)),
    [("date-unpadded", 2), ("date-ambiguous", 2)],
  )
  let cursor = ExternalKeyCursor::new()
  let pairs = []
  run.flush(line => {
    cursor.feed(line, (rule, here, prior) => {
      pairs.push((plan.rules[rule].code, here.row, prior.unwrap().row))
    })
  })
  assert_eq(pairs, [("primary-key-duplicate", 2, 1)])
}

///|
test "Reference5 limits text years to four decimal digits including zero" {
  let doc =
    #|{"fields":[{"name":"y","type":"year"}]}
  let reference = FieldPolicy::Reference5.parse_table_schema(doc).unwrap()
  let expanded = [["10000"], ["-0001"], ["2024Z"], ["2024+01:00"]]
  for policy in [FieldPolicy::StrictV1, FieldPolicy::Frictionless5] {
    let reader = policy.parse_table_schema(doc).unwrap()
    assert_true(reader.validate("t", ["y"], expanded).valid())
    assert_false(reader.validate("t", ["y"], [["0000"]]).valid())
  }
  assert_eq(reference.validate("t", ["y"], expanded).errors.length(), 4)
  let result = reference.validate("t", ["y"], [
    ["0000"],
    ["0001"],
    ["9999"],
    ["٠١٢٣"],
    ["000"],
    ["00000"],
    ["-000"],
    ["1_23"],
    [" 123"],
    ["+123"],
    ["2024.0"],
    ["2024x"],
  ])
  assert_eq(result.table.rows[0], [TemporalValue("0000")])
  assert_eq(result.table.rows[3], [TemporalValue("0123")])
  assert_eq(result.errors.map(e => e.row), [5, 6, 7, 8, 9, 10, 11, 12])
  let explicit =
    #|{"fields":[{"name":"y","type":"year","x-moonfriction-temporal":"four-digits"}]}
  let reader = FieldPolicy::Reference5.parse_table_schema(explicit).unwrap()
  assert_eq(
    reader.validate("t", ["y"], [["0000"], ["0001"], ["10000"]]).errors.map(e => {
      e.row
    }),
    [1, 3],
  )
}

///|
test "Reference5 integer years share canonical CSV keys, bounds and enums" {
  let doc =
    #|{"fields":[{"name":"y","type":"year","constraints":{"minimum":0,"maximum":"9999","enum":["0000",1,9999],"unique":true}}]}
  let reader = FieldPolicy::Reference5.parse_table_schema(doc).unwrap()
  let raw =
    #|[[0],["0000"],[1],["0001"],[9999],[-1],[10000],[1.0],[1e0],[true],[false],[2],[null],[-0]]
  let result = reader.validate_json("t", input_from_json("t", raw).unwrap())
  assert_eq(result.errors.map(e => (e.row, e.code)), [
    (2, "unique"),
    (4, "unique"),
    (6, "type"),
    (7, "type"),
    (8, "type"),
    (9, "type"),
    (10, "type"),
    (11, "type"),
    (12, "enum"),
    (14, "unique"),
  ])
  assert_eq(result.table.rows[0], [TemporalValue("0000")])
  assert_eq(result.table.rows[2], [TemporalValue("0001")])
  assert_eq(result.table.rows[4], [TemporalValue("9999")])
  for
    bad in [
      doc.replaced(":0,", ":10000,"),
      doc.replaced("\"9999\"", "\"10000\""),
      doc.replaced(":0,", ":0.0,"),
      doc.replaced(",1,", ",10000,"),
      doc.replaced("\"0000\"", "\"000\""),
    ] {
    assert_true(FieldPolicy::Reference5.parse_table_schema(bad) is Err(_))
  }
  let bounded = FieldPolicy::Reference5
    .parse_table_schema(doc.replaced(":0,", ":1,"))
    .unwrap()
  assert_eq(
    bounded.validate("t", ["y"], [["0000"], ["0001"]]).errors.map(e => e.code),
    ["minimum"],
  )
}

///|
test "Reference5 shares dates and year zero across CSV and JSON composite keys" {
  let doc =
    #|{"resources":[{"name":"events","path":"./data/events.csv","schema":{
    #|"fields":[{"name":"d","type":"date"},{"name":"y","type":"year"}],"primaryKey":["d","y"]}},
    #|{"name":"visits","format":"json","path":"visits.json","schema":{
    #|"fields":[{"name":"d","type":"date","format":"any"},{"name":"y","type":"year"}],
    #|"foreignKeys":[{"fields":["d","y"],"reference":{"resource":"events","fields":["d","y"]}}]}}]}
  let policy = FieldPolicy::Reference5
  let descriptor = policy.parse_mixed_descriptor(doc).unwrap()
  let visits =
    #|[{"d":"01/02/2024","y":0},{"d":"2024-02-29","y":1},{"d":"2024-02-01","y":0}]
  let warnings = ImportWarnings::new()
  let report = validate_mixed_package(
    descriptor,
    [
      { name: "events", parts: ["d,y\n2024-1-2,0000\n2024-02-29,0001\n"], },
      { name: "visits", parts: [visits], },
    ],
    policy~,
    warnings~,
  )
  assert_eq(report.errors.map(e => (e.resource, e.row, e.code)), [
    ("visits", 3, "foreign-key"),
  ])
  assert_eq(warnings.examples().map(w => (w.0.resource, w.0.row, w.0.code)), [
    ("events", 1, "date-unpadded"),
    ("visits", 1, "date-ambiguous"),
  ])
}

///|
test "import numeric date spacing preserves calendar meaning, strict isolation and source rows" {
  let doc =
    #|{"fields":[{"name":"day","type":"date","format":"any"}]}
  let rows = [
    ["1/ 2/2024"],
    [" 1/2/2024"],
    ["2 - 1 - 2024"],
    [" 1.2.2024"],
    ["29 / 2 / 2024"],
    ["1. 2.2024"],
    ["1/2/ 2024"],
    ["1/2/20 24"],
    ["2/ 29/2023"],
    ["1 /2-2024"],
    ["1 2/1/2024"],
  ]
  for policy in [FieldPolicy::Frictionless5, FieldPolicy::Reference5] {
    let warnings = ImportWarnings::new()
    let result = policy
      .parse_table_schema(doc)
      .unwrap()
      .validate("calendar", ["day"], rows, warnings~)
    assert_eq(result.errors.map(e => e.row), [6, 7, 8, 9, 10, 11])
    assert_eq(warnings.examples().map(e => e.0.row), [1, 2, 3, 4])
    for
      i, expected in [
        "2024-01-02", "2024-01-02", "2024-02-01", "2024-01-02", "2024-02-29",
      ] {
      assert_eq(result.table.rows[i][0], TemporalValue(expected))
    }
  }
  assert_eq(
    parse_table_schema(doc).unwrap().validate("calendar", ["day"], rows).errors.length(),
    rows.length(),
  )
}
