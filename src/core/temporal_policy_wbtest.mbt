///|
test "temporal choices affect only the specified field and preserve defaults" {
  let schema = parse_table_schema(
    (
      #|{"fields":[
      #|{"name":"raw","type":"date","x-moonfriction-temporal":"unpadded"},
      #|{"name":"us","type":"date","format":"any","x-moonfriction-temporal":"month-first"},
      #|{"name":"eu","type":"date","format":"any","x-moonfriction-temporal":"day-first"},
      #|{"name":"instant","type":"datetime","x-moonfriction-temporal":"assume-utc"},
      #|{"name":"yr","type":"year","x-moonfriction-temporal":"four-digits"}]}
    ),
  ).unwrap()
  let rows = [
    ["2024-1-1", "01/02/2024", "01/02/2024", "2024-01-01T12:00:00", "0001"],
    [
      "2024-02-29", "29-02-2024", "02.29.2024", "2024-03-01T00:00:00.012345670+01:00",
      "9999",
    ],
  ]
  let report = schema.validate("t", schema.fields.map(f => f.name), rows)
  assert_true(report.valid())
  assert_eq(report.table.rows, [
    [
      TemporalValue("2024-01-01"),
      TemporalValue("2024-01-02"),
      TemporalValue("2024-02-01"),
      TemporalValue("2024-01-01T12:00:00Z"),
      TemporalValue("0001"),
    ],
    [
      TemporalValue("2024-02-29"),
      TemporalValue("2024-02-29"),
      TemporalValue("2024-02-29"),
      TemporalValue("2024-02-29T23:00:00.01234567Z"),
      TemporalValue("9999"),
    ],
  ])
  assert_true(normalize_temporal("date", "2024-1-1") is Err(_))
  assert_true(normalize_temporal_format("date", "01/02/2024", "any") is Err(_))
  assert_true(normalize_temporal("datetime", "2024-01-01T12:00:00") is Err(_))
  assert_eq(normalize_temporal("year", "20241"), Ok("20241"))
}

///|
test "invalid temporal choices fail at descriptor parsing even on empty tables" {
  for
    spec in [
      (
        #|{"type":"date","x-moonfriction-temporal":null}
      ),
      (
        #|{"type":"date","x-moonfriction-temporal":true}
      ),
      (
        #|{"type":"date","x-moonfriction-temporal":"month-first"}
      ),
      (
        #|{"type":"date","format":"any","x-moonfriction-temporal":"unpadded"}
      ),
      (
        #|{"type":"datetime","format":"%Y-%m-%d","x-moonfriction-temporal":"assume-utc"}
      ),
      (
        #|{"type":"integer","x-moonfriction-temporal":"four-digits"}
      ),
      (
        #|{"type":"year","x-moonfriction-temporal":"unknown"}
      ),
      (
        #|{"type":"date","format":"x-moonfriction-unpadded"}
      ),
      (
        #|{"type":"date","x-moonfriction-temporal":"unpadded","constraints":{"unknown":true}}
      ),
    ] {
    let text = "{\"fields\":[{\"name\":\"d\"," + spec[1:].to_owned() + "]}"
    let errors = parse_table_schema(text).unwrap_err()
    assert_true(errors.any(e => e.row == 0 && e.field == "d"))
  }
  let misplaced =
    #|{"fields":[{"name":"d","type":"date"}],"x-moonfriction-temporal":"unpadded"}
  assert_true(parse_table_schema(misplaced) is Err(_))
}

///|
test "date policies preserve required, enum, range, missing and duplicate checks" {
  let text =
    #|{"missingValues":["NA"],"fields":[{"name":"d","type":"date","format":"any","x-moonfriction-temporal":"month-first",
    #|"constraints":{"required":true,"unique":true,"enum":["01/02/2024","2024-01-04"],"minimum":"01/02/2024","maximum":"01/04/2024"}}]}
  let schema = parse_table_schema(text).unwrap()
  let report = schema.validate("t", ["d"], [
    ["2024-01-02"],
    ["01/02/2024"],
    ["NA"],
    ["2024-01-01"],
    ["2024-02-01"],
    ["02/30/2024"],
    [""],
  ])
  assert_eq(report.errors.map(e => (e.row, e.code)), [
    (2, "unique"),
    (3, "required"),
    (4, "enum"),
    (4, "minimum"),
    (5, "enum"),
    (5, "maximum"),
    (6, "type"),
    (7, "type"),
  ])
  let changes = diff_table_schemas(
    schema,
    parse_table_schema(text.replaced("month-first", "day-first")).unwrap(),
  )
  assert_true(changes.any(c => c.rule == "format" && c.impact == "review"))
}

///|
test "missing timezone is an explicit UTC agreement with exact second fractions" {
  let text =
    #|{"fields":[{"name":"ts","type":"datetime","x-moonfriction-temporal":"assume-utc","constraints":{"unique":true,"minimum":"2024-01-01T00:00:00.00000001"}}]}
  let schema = parse_table_schema(text).unwrap()
  let report = schema.validate("t", ["ts"], [
    ["2024-01-01T00:00:00.000000010"],
    ["2023-12-31T19:00:00.00000001-05:00"],
    ["2024-01-01T00:00:00Z"],
    ["2024-01-01T00:00:00.00000002"],
  ])
  assert_eq(report.errors.map(e => (e.row, e.code)), [
    (2, "unique"),
    (3, "minimum"),
  ])
  for
    raw in [
      "2024-01-01T00:00:00.", "2024-01-01T00:00:00+", "2024-01-01T00:00:00+24:00",
      "2024-01-01T00:00:00Zx", "2024-01-01T00:00", "2024-01-01T00:00:60", "2023-02-29T00:00:00",
      "2024-1-1T00:00:00", "2024-01-01 00:00:00",
    ] {
    assert_eq(schema.validate("t", ["ts"], [[raw]]).errors[0].code, "type")
  }
}

///|
test "four-digit year applies to numeric JSON, bounds, enums and hand-built fields" {
  let text =
    #|{"fields":[{"name":"y","type":"year","x-moonfriction-temporal":"four-digits","constraints":{"required":true,"minimum":2000,"maximum":"2024","enum":["2000",2024]}}]}
  let schema = parse_table_schema(text).unwrap()
  let input = input_from_json(
    "t", "[[2000],[\"2024\"],[20241],[\"20241\"],[null],[1999],[2025]]",
  ).unwrap()
  let report = schema.validate_json("t", input)
  assert_eq(report.errors.map(e => (e.row, e.code)), [
    (3, "type"),
    (4, "type"),
    (5, "required"),
    (6, "enum"),
    (6, "minimum"),
    (7, "enum"),
    (7, "maximum"),
  ])
  for raw in ["0000", "111", "-2024", "2024Z", "2024+08:00", "２０２４"] {
    assert_eq(schema.validate("t", ["y"], [[raw]]).errors[0].code, "type")
  }
  for
    bad in [
      text.replaced("2000", "20000"),
      text.replaced("2024", "20241"),
      text.replaced("2000,", "20000,"),
      text.replaced("2024]", "20241]"),
      text.replaced("\"2024\",", "\"20241\","),
    ] {
    assert_true(parse_table_schema(bad) is Err(_))
  }
  for
    f in [
      { ..schema.fields[0], temporal_maximum: Some("20241"), },
      { ..schema.fields[0], enum_values: Some([TemporalValue("20241")]), },
    ] {
    assert_eq(validate_table("t", [f], ["y"], []).errors[0].code, "schema")
  }
}
