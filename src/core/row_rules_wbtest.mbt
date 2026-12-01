///|
fn numeric_rule_schema(
  left_kind : String,
  right_kind : String,
  op : String,
) -> String {
  let schema : Json = {
    "fields": [
      { "name": "a", "type": left_kind },
      { "name": "b", "type": right_kind },
    ],
    "x-moonfriction-rowRules": [{ "left": "a", "op": op, "right": "b" }],
  }
  schema.stringify()
}

///|
test "row rule descriptor rejects malformed shapes, operators and operands" {
  let text = numeric_rule_schema("integer", "number", "<=")
  let rule = "[{\"left\":\"a\",\"op\":\"<=\",\"right\":\"b\"}]"
  let template =
    #|{"fields":[{"name":"a","type":"integer"},{"name":"b","type":"number"}],"x-moonfriction-rowRules":
  for
    bad in [
      "null",
      "{}",
      "[0]",
      "[{}]",
      "[{\"left\":7,\"op\":\"=\",\"right\":\"b\"}]",
      rule.replaced("\"a\"", "\"missing\""),
      rule.replaced("\"b\"", "\"\""),
      rule.replaced("\"<=\"", "\"==\""),
      rule.replaced("\"op\"", "\"typo\":true,\"op\""),
    ] {
    let schema = template + bad + "}"
    let descriptor = "{\"resources\":[{\"name\":\"r\",\"path\":\"r.csv\",\"schema\":" +
      schema +
      "}]}"
    for
      failures in [
        parse_table_schema(schema).unwrap_err(),
        parse_descriptor(descriptor).unwrap_err(),
      ] {
      assert_true(failures.all(e => e.code == "row-rule-schema" && e.row == 0))
    }
  }
  for (a, b) in [("string", "integer"), ("number", "date"), ("year", "number")] {
    assert_eq(
      parse_table_schema(numeric_rule_schema(a, b, "=")).unwrap_err()[0].code,
      "row-rule-schema",
    )
  }
  assert_true(
    parse_table_schema(template + "[]}").unwrap().row_rules.is_empty(),
  )
  let parsed = parse_table_schema(text).unwrap()
  assert_eq(parsed.row_rules, [{ left: "a", op: LessEqual, right: "b", }])
  let invalid = {
    ..parsed,
    row_rules: [{ left: "a", op: Equal, right: "gone", }],
  }
  assert_eq(
    RowValidator::new("t", invalid, ["a", "b"]).unwrap_err()[0].field,
    "gone",
  )
}

///|
test "exact mixed numeric comparisons, missing values and conversion errors agree across row validators" {
  let schema = parse_table_schema(numeric_rule_schema("integer", "number", "<")).unwrap()
  let values = [
    ["9007199254740993", "9007199254740993.0000000000000001"],
    ["92233720368547758081234", "92233720368547758081233.99999999"],
    ["4", "4"],
    ["bad", "3"],
    ["5", ""],
    ["", "-INF"],
    ["-2", "INF"],
    ["0", "-INF"],
    ["0", "NaN"],
    ["+0001", "10e-1"],
  ]
  let header = ["a", "b"]
  let report = schema.validate("cycles", header, values)
  assert_eq(report.errors.map(e => (e.row, e.code)), [
    (2, "row-rule"),
    (3, "row-rule"),
    (4, "type"),
    (8, "row-rule"),
    (9, "row-rule"),
    (10, "row-rule"),
  ])
  assert_eq(report.errors[1].field, "a")
  assert_eq(report.errors[1].message, "Expected a < b (a=4, b=4)")
  let stream = RowValidator::new("cycles", schema, header).unwrap()
  for row in values {
    stream.feed(row)
  }
  assert_eq(stream.finish().errors, report.errors)
  let json = input_from_json("cycles", @json.to_json(values).stringify()).unwrap()
  assert_eq(schema.validate_json("cycles", json).errors, report.errors)
  let stream_json = RowValidator::new("cycles", schema, header).unwrap()
  for row in json.rows {
    stream_json.feed_json(row)
  }
  assert_eq(stream_json.finish().errors, report.errors)
  let exact_json = input_from_json(
    "cycles", "[[9007199254740993,9007199254740993.0000000000000001],[92233720368547758081234,92233720368547758081233.99999999]]",
  ).unwrap()
  assert_eq(schema.validate_json("cycles", exact_json).errors, [
    report.errors[0],
  ])
}

///|
test "numeric row relation truth table includes NaN, infinity, signed zero and unbounded exponents" {
  // Each pair is labelled by its independently expected numeric order.
  let samples : Array[(String, String, Int32?)] = [
    ("NaN", "NaN", None),
    ("NaN", "4", None),
    ("INF", "NaN", None),
    ("INF", "INF", Some(0)),
    ("-INF", "-INF", Some(0)),
    ("-INF", "INF", Some(-1)),
    ("1e9999999999999999999", "INF", Some(-1)),
    ("0", "1e-9999999999999999999", Some(-1)),
    ("-0e-90", "+0", Some(0)),
    ("1.21", "1.3", Some(-1)),
    ("1.9", "1.11", Some(1)),
    ("-1.21", "-1.3", Some(1)),
    ("1.2", "1.200001", Some(-1)),
    ("1234e3", "1.234e6", Some(0)),
  ]
  for op in ["<", "<=", "="] {
    let s = parse_table_schema(numeric_rule_schema("number", "number", op)).unwrap()
    for (a, b, expected) in samples {
      for (x, y, order) in [(a, b, expected), (b, a, expected.map(v => -v))] {
        let pass = match (op, order) {
          ("<", Some(c)) => c < 0
          ("<=", Some(c)) => c <= 0
          ("=", Some(c)) => c == 0
          _ => false
        }
        assert_eq(s.validate("r", ["a", "b"], [[x, y]]).valid(), pass)
      }
    }
  }
}

///|
test "fractional values with differently sized significands obey min and max" {
  let schema = parse_table_schema(
    (
      #|{"fields":[{"name":"n","type":"number","constraints":{"minimum":1.21,"maximum":1.9}}]}
    ),
  ).unwrap()
  let report = schema.validate("prices", ["n"], [["1.3"], ["1.11"], ["1.901"]])
  assert_eq(report.errors.map(e => (e.row, e.code)), [
    (2, "minimum"),
    (3, "maximum"),
  ])
}

///|
test "batch packages, external and snapshot projections enforce the same cross-field rule" {
  let text = numeric_rule_schema("integer", "integer", "<")
  let d = parse_descriptor(
    "{\"resources\":[{\"name\":\"cycles\",\"path\":\"cycles.csv\",\"schema\":" +
    text +
    "}]}",
  ).unwrap()
  let batch = validate_package(d, [
    { name: "cycles", header: ["a", "b"], rows: [["4", "4"]], },
  ])
  assert_eq(batch.errors.map(e => e.code), ["row-rule"])
  let json = input_from_json("cycles", "[{\"a\":4,\"b\":4}]").unwrap()
  assert_eq(validate_json_package(d, [json]).errors, batch.errors)
  let external = ExternalPlan::new(d).unwrap()
  let errors = []
  let ids = []
  external.feed(
    0,
    ["4", "4"],
    [""],
    { row: 1, file: 0, start_line: 2, end_line: 2, },
    _ => (),
    (id, e) => {
      ids.push(id)
      errors.push(e)
    },
  )
  assert_eq(ids, [-1])
  assert_eq(errors, batch.errors)
  let snapshot = SnapshotPlan::new(d, "cycles", ["a"]).unwrap()
  errors.clear()
  snapshot.project(
    0,
    true,
    ["4", "4"],
    [""],
    1,
    (_, _) => abort("invalid index entry"),
    e => errors.push(e),
  )
  assert_eq(errors, batch.errors)
}

///|
test "schema diff and measured impact use declared rules" {
  let current = parse_table_schema(numeric_rule_schema("number", "number", "<")).unwrap()
  let old = { ..current, row_rules: [], }
  let added = diff_table_schemas(old, current)
  assert_eq(added.map(x => (x.rule, x.impact)), [
    ("x-moonfriction-rowRules", "tightened"),
  ])
  assert_eq(diff_table_schemas(current, old)[0].impact, "relaxed")
  assert_true(diff_table_schemas(current, current).is_empty())
  let impact = SchemaImpact::new("cycles", old, current, ["a", "b"]).unwrap()
  impact.feed(["4", "4"], lines=(2, 3))
  impact.feed(["1.21", "1.3"], lines=(4, 4))
  assert_eq(impact.finish().newly_invalid, 1)
  assert_eq(impact.finish().regressions[0].diagnostic.code, "row-rule")
  assert_eq(impact.finish().regressions[0].lines, Some((2, 3)))
}
