///|
test "switching the pattern mode preserves the independent year and date policies" {
  let source =
    #|{"fields":[{"name":"id","constraints":{"pattern":"\\w+"}},{"name":"year","type":"year"},{"name":"day","type":"date"}]}
  for policy in [FieldPolicy::StrictV1, Frictionless5, Reference5] {
    for mode in [PatternMode::Xsd, Python] {
      let schema = policy
        .with_patterns(mode)
        .parse_table_schema(source)
        .unwrap()
      let warnings = ImportWarnings::new()
      let result = schema.validate(
        "orders",
        ["id", "year", "day"],
        [
          ["货_01", "2024", "2024-01-01"],
          ["A😀", "2024", "2024-01-01"],
          ["A", "10000", "2024-01-01"],
          ["A", "2024", "2024-2-9"],
        ],
        warnings~,
      )
      let expected = [(if mode is Xsd { 1 } else { 2 }, "pattern")]
      if policy is Reference5 {
        expected.push((3, "type"))
      }
      if policy is StrictV1 {
        expected.push((4, "type"))
      }
      assert_eq(result.errors.map(e => (e.row, e.code)), expected)
      assert_eq(
        warnings.examples().map(w => w.0.code),
        if policy is StrictV1 {
          []
        } else {
          ["date-unpadded"]
        },
      )
    }
  }
}

///|
test "warn on opposite pattern verdicts without changing missing or failed cells" {
  let source =
    #|{"fields":[{"name":"id","constraints":{"pattern":"\\w+","required":true}}]}
  let schema = FieldPolicy::Frictionless5.parse_table_schema(source).unwrap()
  let warnings = ImportWarnings::new()
  let rows = [[""], ["货01"], ["货_01"], ["A😀"], ["a-b"]]
  let result = schema.validate("orders", ["id"], rows, warnings~)
  assert_eq(result.errors.map(e => (e.row, e.code)), [
    (1, "required"),
    (3, "pattern"),
    (5, "pattern"),
  ])
  assert_eq(warnings.examples().map(w => (w.0.row, w.0.code)), [
    (3, "pattern-dialect"),
    (4, "pattern-dialect"),
  ])
  let bulk = ImportWarnings::new()
  let report = schema.validate(
    "orders",
    ["id"],
    Array::make(115, ["A😀"]),
    warnings=bulk,
  )
  assert_true(report.valid())
  assert_eq(bulk.count(), 115L)
  assert_eq(bulk.examples().length(), 100)
}

///|
test "descriptor diagnostics never switch dialects or suggest an invalid expression" {
  let source =
    #|{"fields":[{"name":"price","constraints":{"pattern":"\\$[0-9]+"}}]}
  let reader = FieldPolicy::Frictionless5
  assert_true(reader.with_patterns(Python).parse_table_schema(source) is Ok(_))
  guard reader.parse_table_schema(source) is Err(issues) else {
    fail("expected a descriptor error")
  }
  assert_true(issues[0].message.contains("--pattern-mode python"))
  guard reader.parse_table_schema(source.replaced("[0-9]+", "["))
    is Err(invalid) else {
    fail("expected a malformed rule")
  }
  assert_false(invalid[0].message.contains("--pattern-mode python"))
}
