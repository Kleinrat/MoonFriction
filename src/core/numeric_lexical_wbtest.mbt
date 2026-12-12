///|
test "decimal shorthands have one logical representation" {
  for
    pair in [
      (".5", "0.5"),
      ("5.", "5"),
      ("+.5", "0.5"),
      ("-.5", "-0.5"),
      (".5E1", "5"),
      ("5.E-1", "0.5"),
      ("-.0", "0"),
      (".123456789012345678901", "0.123456789012345678901"),
      (".1E100000", "1E99999"),
    ] {
    assert_eq(cast_cell(pair.0, Number, []), cast_cell(pair.1, Number, []))
  }
  for
    raw in [
      ".", "+.", "-.", "e1", ".e1", "+", "-", ".5E", "5.E+", "-.5e-", "5..", ".5.",
    ] {
    assert_true(cast_cell(raw, Number, []) is Err(_))
  }
}

///|
test "shorthand bounds enums and unique constrain logical values" {
  let schema = parse_table_schema(
    (
      #|{"fields":[{"name":"v","type":"number","constraints":{"minimum":".5","maximum":"5.","enum":["+.5",".5E1"],"unique":true}}]}
    ),
  ).unwrap()
  let report = schema.validate("a", ["v"], [
    [".5"],
    ["0.50"],
    ["5."],
    [".4"],
    ["5.1"],
    ["1"],
  ])
  assert_eq(report.errors.map(e => (e.code, e.row)), [
    ("unique", 2),
    ("enum", 4),
    ("minimum", 4),
    ("enum", 5),
    ("maximum", 5),
    ("enum", 6),
  ])
  assert_eq(report.table.rows[0][0], NumberValue(0.5))
  assert_eq(report.table.rows[2][0], NumberValue(5.0))
  let json = schema.validate_json(
    "a",
    input_from_json("a", "[[\".5\"],[0.50],[\"5.\"],[\".4\"],[5.1],[1]]").unwrap(),
  )
  assert_eq(json.errors, report.errors)
  let stream = RowValidator::new("a", schema, ["v"]).unwrap()
  for row in [[".5"], ["0.50"], ["5."], [".4"], ["5.1"], ["1"]] {
    stream.feed(row)
  }
  assert_eq(stream.finish().errors, report.errors)
}

///|
test "unit-bearing integer bounds retain exactness" {
  let schema = parse_table_schema(
    (
      #|{"fields":[{"name":"v","type":"integer","bareNumber":false,"constraints":{"minimum":"95元","maximum":"100元","enum":["95元","100元"],"unique":true}}]}
    ),
  ).unwrap()
  let report = schema.validate("a", ["v"], [
    ["95元"],
    ["95"],
    ["100元"],
    ["94元"],
    ["101元"],
    ["99元"],
  ])
  assert_eq(report.errors.map(e => (e.code, e.row)), [
    ("unique", 2),
    ("enum", 4),
    ("minimum", 4),
    ("enum", 5),
    ("maximum", 5),
    ("enum", 6),
  ])
  assert_eq(report.table.rows[0][0], IntegerValue(95L))
  assert_eq(report.table.rows[2][0], IntegerValue(100L))
  let big = parse_table_schema(
    (
      #|{"fields":[{"name":"v","type":"integer","bareNumber":false,"constraints":{"minimum":"9223372036854775809元","maximum":"9223372036854775811元"}}]}
    ),
  ).unwrap()
  assert_eq(
    big.validate("a", ["v"], [
      ["9223372036854775808元"],
      ["9223372036854775810元"],
      ["9223372036854775812元"],
    ]).errors.map(e => (e.code, e.row)),
    [("minimum", 1), ("maximum", 3)],
  )
  for
    descriptor in [
      (
        #|{"fields":[{"name":"v","type":"integer","constraints":{"minimum":"95元"}}]}
      ),
      (
        #|{"fields":[{"name":"v","type":"integer","bareNumber":false,"constraints":{"minimum":"100元","maximum":"95元"}}]}
      ),
      (
        #|{"fields":[{"name":"v","type":"integer","bareNumber":false,"constraints":{"minimum":"95.5元"}}]}
      ),
    ] {
    assert_true(parse_table_schema(descriptor) is Err(_))
  }
}
