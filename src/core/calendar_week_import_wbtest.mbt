///|
test "imported week fallback is order independent, never enabled by a wire format" {
  for
    (format, raw, expected) in [
      ("%U", "05", "1900-01-01"),
      ("%W", "0", "1900-01-01"),
      ("%G-W%V-%u %W", "2024-W09-4 11", "1900-03-15"),
      ("%W %G-W%V-%u", "11 2024-W09-4", "1900-03-15"),
      ("%U %G-W%V-%u %Y", "01 2024-W09-1 2023", "2023-01-02"),
      ("%G-W%V-%u %W", "2015-W01-2 53", "1901-01-01"),
    ] {
    let document = (
      { "fields": [{ "name": "d", "type": "date", "format": format }] } : Json).stringify()
    assert_true(parse_table_schema(document) is Err(_))
    for policy in [FieldPolicy::Frictionless5, FieldPolicy::Reference5] {
      let reader = policy.parse_table_schema(document).unwrap()
      let warnings = ImportWarnings::new()
      let result = reader.validate(
        "days",
        ["d"],
        [[raw], [""], ["bad"]],
        warnings~,
      )
      assert_eq(result.table.rows[0][0], TemporalValue(expected))
      assert_eq(result.errors.map(e => (e.row, e.code)), [(3, "type")])
      assert_eq(warnings.examples().map(e => (e.0.row, e.0.code)), [
        (1, "date-week-ambiguous"),
      ])
    }
  }
  for
    format in [
      ImportWeek + "%U",
      "%G %W",
      "%G-W%V %U",
      "%G-W%V-%u %W %j",
      "%%W",
      "%U %U",
      "%U %W",
    ] {
    let document = (
      { "fields": [{ "name": "d", "type": "date", "format": format }] } : Json).stringify()
    assert_true(
      FieldPolicy::Frictionless5.parse_table_schema(document) is Err(_),
    )
  }
}

///|
test "week interpretation reaches bounds, enums and compound datetime rollover" {
  let schema =
    #|{"fields":[{"name":"d","type":"date","format":"%G-W%V-%u %W","constraints":{"unique":true,"minimum":"2024-W09-4 11","enum":["2024-W09-4 11"]}},{"name":"t","type":"datetime","format":"%U %H:%M%z"}]}
  let reader = FieldPolicy::Reference5.parse_table_schema(schema).unwrap()
  let warnings = ImportWarnings::new()
  let result = reader.validate(
    "t",
    ["d", "t"],
    [
      ["2024-W09-4 11", "05 00:30+0100"],
      ["2023-W12-4 11", ""],
      ["2024-W09-4 10", ""],
      ["2024-W00-4 11", ""],
      ["2024-W09-8 11", ""],
      ["2024-W54-4 11", ""],
      ["2024-W09-4 54", ""],
    ],
    warnings~,
  )
  assert_eq(result.table.rows[0][1], TemporalValue("1899-12-31T23:30:00Z"))
  assert_eq(result.errors.map(e => (e.row, e.code)), [
    (2, "unique"),
    (3, "enum"),
    (3, "minimum"),
    (4, "type"),
    (5, "type"),
    (6, "type"),
    (7, "type"),
  ])
  assert_eq(warnings.count(), 4L)
}
