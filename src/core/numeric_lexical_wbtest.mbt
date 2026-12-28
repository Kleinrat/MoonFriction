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

///|
test "unit-bearing decimal digits survive boundaries and stay exact" {
  for kind in ["number", "integer"] {
    let schema = parse_table_schema(
      "{\"fields\":[{\"name\":\"v\",\"type\":\"\{kind}\",\"bareNumber\":false,\"constraints\":{\"maximum\":9}}]}",
    ).unwrap()
    let csv = schema.validate("a", ["v"], [
      ["￥９5元"],
      ["1２"],
      ["١3"],
      ["𝟡5"],
      ["９５"],
      ["5元"],
    ])
    assert_eq(csv.errors.map(e => (e.code, e.row)), [
      ("maximum", 1),
      ("maximum", 2),
      ("maximum", 3),
      ("maximum", 4),
      ("maximum", 5),
    ])
    let inline = schema.validate_json(
      "a",
      input_from_json(
        "a", "[[\"￥９5元\"],[\"1２\"],[\"١3\"],[\"𝟡5\"],[\"９５\"],[\"5元\"]]",
      ).unwrap(),
    )
    assert_eq(inline.errors, csv.errors)
    assert_eq(inline.table.rows, csv.table.rows)
  }
  let exact = parse_table_schema(
    (
      #|{"fields":[{"name":"v","type":"integer","bareNumber":false,"constraints":{"minimum":"￥９223372036854775809元","unique":true}}]}
    ),
  ).unwrap()
  assert_eq(
    exact.validate("a", ["v"], [
      ["9223372036854775808"],
      ["9223372036854775809"],
      ["￥９22337203685477580９元"],
    ]).errors.map(e => (e.code, e.row)),
    [("minimum", 1), ("unique", 3)],
  )
}

///|
test "do not truncate decimals or strip digits hidden behind punctuation" {
  let schema = parse_table_schema(
    (
      #|{"fields":[{"name":"v","type":"number","bareNumber":false,"constraints":{"enum":["0.5","95","12000"]}}]}
    ),
  ).unwrap()
  let report = schema.validate("a", ["v"], [
    ["$.５"],
    ["Rs. 95"],
    ["95 kr."],
    ["12E３"],
    ["9元5"],
    ["９.５元"],
    ["5.."],
    ["9９a5"],
  ])
  assert_eq(report.errors.map(e => (e.code, e.row)), [
    ("type", 5),
    ("enum", 6),
    ("type", 7),
    ("type", 8),
  ])
  let localized = parse_table_schema(
    (
      #|{"fields":[{"name":"v","type":"number","bareNumber":false,"decimalChar":",","groupChar":".","constraints":{"enum":[1234.5]}}]}
    ),
  ).unwrap()
  assert_true(
    localized.validate("a", ["v"], [["€１.2３4,５元"]]).errors.is_empty(),
  )
  assert_true(
    parse_table_schema(
      (
        #|{"fields":[{"name":"v","type":"number","bareNumber":false,"groupChar":"９"}]}
      ),
    )
    is Err(_),
  )
}

///|
test "undeclared trailing punctuation leaves localized values and keys intact" {
  let schema = parse_table_schema(
    (
      #|{"fields":[{"name":"v","type":"number","bareNumber":false,"decimalChar":",","constraints":{"maximum":"1234.","unique":true}}]}
    ),
  ).unwrap()
  let rows = [
    ["1234."],
    ["1234"],
    ["€-12,5."],
    ["１２,２５．"],
    ["1,25E+2."],
    ["1235."],
    ["1.234."],
    ["1.234"],
    ["1,2,3."],
    [".5"],
  ]
  let result = schema.validate("a", ["v"], rows)
  assert_eq(result.errors.map(e => (e.code, e.row)), [
    ("unique", 2),
    ("maximum", 6),
    ("type", 7),
    ("type", 8),
    ("type", 9),
    ("type", 10),
  ])
  assert_eq(result.table.rows[0][0], NumberValue(1234.0))
  assert_eq(result.table.rows[2][0], NumberValue(-12.5))
  assert_eq(result.table.rows[3][0], NumberValue(12.25))
  assert_eq(result.table.rows[4][0], NumberValue(125.0))
  let input = input_from_json("a", @json.to_json(rows).stringify()).unwrap()
  assert_eq(schema.validate_json("a", input).errors, result.errors)
  let stream = RowValidator::new("a", schema, ["v"]).unwrap()
  for row in rows {
    stream.feed(row)
  }
  assert_eq(stream.finish().errors, result.errors)
}

///|
test "declared numeric separators and strict inputs are never trimmed as units" {
  let custom : NumericFormat = { bare: false, decimal: "@", group: Some("#"), }
  assert_eq(normalize_physical_number("1#234@50.", custom), Ok("1234.50"))
  for raw in ["1#234#", "1#23@4#", "1.23@4.", "1.234."] {
    assert_true(normalize_physical_number(raw, custom) is Err(_))
  }
  let grouped = { ..custom, group: Some("."), }
  assert_eq(normalize_physical_number("1.234@5", grouped), Ok("1234.5"))
  assert_true(normalize_physical_number("1.234.", grouped) is Err(_))
  let strict = { ..custom, bare: true, decimal: ",", }
  for raw in ["1234.", "1.234.", "1.234"] {
    assert_true(normalize_physical_number(raw, strict) is Err(_))
  }
  for kind in [Number, Integer] {
    for raw in ["$01", "01%", " 0 1 ", "1\t2", "\r\n ", "\u00A01\u00A0"] {
      assert_true(cast_cell(raw, kind, [""]) is Err(_))
    }
  }
}

///|
test "integer and number ignore XML boundary whitespace after exact missing checks" {
  assert_eq(cast_cell(" 01 ", Text, []), Ok(TextValue(" 01 ")))
  for kind in [Integer, Number] {
    let one : Cell = if kind == Integer {
      IntegerValue(1L)
    } else {
      NumberValue(1.0)
    }
    for raw in [" 01 ", "\r+1\n", "\t１ ", "\n\t1\r\n"] {
      assert_eq(cast_cell(raw, kind, ["1"]), Ok(one))
      assert_eq(cast_json_cell(Json::string(raw), kind, ["1"]), Ok(one))
      assert_eq(cast_cell(raw, kind, [raw]), Ok(Missing))
    }
    let schema = parse_table_schema(
      "{\"fields\":[{\"name\":\"v\",\"type\":\"\{kind_label(kind)}\",\"bareNumber\":true,\"constraints\":{\"minimum\":\" 1\",\"enum\":[\"1 \"],\"unique\":true}}]}",
    ).unwrap()
    let rows = [[" 01 "], ["1"], ["\t0\r"], [" 1 0 "], [" "], [""]]
    let result = schema.validate("a", ["v"], rows)
    assert_eq(result.table.rows[0][0], one)
    assert_eq(result.errors.map(e => (e.code, e.row)), [
      ("unique", 2),
      ("enum", 3),
      ("minimum", 3),
      ("type", 4),
      ("type", 5),
    ])
    let json = input_from_json("a", @json.to_json(rows).stringify()).unwrap()
    assert_eq(schema.validate_json("a", json).errors, result.errors)
    let stream = RowValidator::new("a", schema, ["v"]).unwrap()
    for row in rows {
      stream.feed(row)
    }
    assert_eq(stream.finish().errors, result.errors)
  }
}

///|
test "padded numeric keys agree across primary foreign and snapshot lookups" {
  let schema = parse_table_schema(
    (
      #|{"fields":[{"name":"i","type":"integer"},{"name":"v","type":"number"}]}
    ),
  ).unwrap()
  let header = ["i", "v"]
  let padded = [" 01 ", "\t.5\r"]
  let plain = ["1", "0.50"]
  let reference = schema.validate("a", header, [padded])
  let probes = schema.validate("b", header, [plain, [" 1 ", " 0.51"]])
  assert_true(reference.valid() && probes.valid())
  let both = schema.validate("a", header, [padded, plain]).table
  assert_eq(validate_primary_key(both, header).map(e => (e.code, e.row)), [
    ("primary-key-duplicate", 2),
  ])
  let index = ForeignKeyIndex::new(reference.table, header).unwrap()
  assert_eq(index.validate(probes.table, header).map(e => (e.code, e.row)), [
    ("foreign-key", 2),
  ])
  let descriptor = parse_mixed_descriptor(
    (
      #|{"resources":[{"name":"a","path":"a.csv","schema":{"fields":[{"name":"i","type":"integer"},{"name":"v","type":"number"}],"foreignKeys":[{"fields":["i","v"],"reference":{"resource":"","fields":["i","v"]}}]}}]}
    ),
  ).unwrap()
  let plan = SnapshotPlan::new(descriptor, "a", header).unwrap()
  let keys = []
  for (reference, row) in [(true, padded), (false, plain)] {
    plan.project(0, reference, row, [""], 1, (_, key) => keys.push(key), e => {
      abort(e.message)
    })
  }
  assert_eq(keys.length(), 2)
  assert_eq(keys[0], keys[1])
}

///|
test "numeric padding preserves explicit separators and exact magnitudes" {
  assert_eq(
    cast_cell("\t9223372036854775808 ", Integer, []),
    cast_cell("9223372036854775808", Integer, []),
  )
  assert_eq(
    cast_cell(" -.123456789012345678901E+2\n", Number, []),
    cast_cell("-12.3456789012345678901", Number, []),
  )
  let grouped = parse_table_schema(
    (
      #|{"fields":[{"name":"v","type":"number","decimalChar":",","groupChar":" "}]}
    ),
  ).unwrap()
  let report = grouped.validate("a", ["v"], [
    [" 1 234,5 "],
    ["1  234,5"],
    ["123,4 5"],
    [" 1,25E+2\t"],
    [" 1,25E+ "],
  ])
  assert_eq(report.table.rows[0][0], NumberValue(1234.5))
  assert_eq(report.table.rows[3][0], NumberValue(125.0))
  assert_eq(report.errors.map(e => (e.code, e.row)), [
    ("type", 2),
    ("type", 3),
    ("type", 5),
  ])
  let spaced = parse_table_schema(
    (
      #|{"fields":[{"name":"v","type":"number","decimalChar":" "}]}
    ),
  ).unwrap()
  let decimals = spaced.validate("a", ["v"], [[" 5"], ["1 5"]])
  assert_true(decimals.valid())
  assert_eq(decimals.table.rows, [[NumberValue(0.5)], [NumberValue(1.5)]])
}

///|
test "unit signs and decimal marks have the same meaning in bounds and keys" {
  let schema = parse_table_schema(
    (
      #|{"fields":[{"name":"v","type":"number","bareNumber":false,"constraints":{"maximum":"－．５元","enum":["−.5","﹣９５元"],"unique":true}}]}
    ),
  ).unwrap()
  let rows = [
    ["￥−．５元"],
    ["-5e﹣1"],
    ["﹣９５元"],
    ["＋９５元"],
    ["5E−"],
  ]
  let expected = [("unique", 2), ("enum", 4), ("maximum", 4), ("type", 5)]
  let result = schema.validate("a", ["v"], rows)
  assert_eq(result.errors.map(e => (e.code, e.row)), expected)
  assert_eq(result.table.rows[0][0], NumberValue(-0.5))
  let input = input_from_json(
    "a", "[[\"￥−．５元\"],[\"-5e﹣1\"],[\"﹣９５元\"],[\"＋９５元\"],[\"5E−\"]]",
  ).unwrap()
  assert_eq(schema.validate_json("a", input).errors, result.errors)
  let stream = RowValidator::new("a", schema, ["v"]).unwrap()
  for row in rows {
    stream.feed(row)
  }
  assert_eq(stream.finish().errors, result.errors)
  let integer = parse_table_schema(
    (
      #|{"fields":[{"name":"v","type":"integer","bareNumber":false,"constraints":{"minimum":"−9223372036854775809元"}}]}
    ),
  ).unwrap()
  assert_eq(
    integer.validate("a", ["v"], [
      ["－9223372036854775810元"],
      ["−9223372036854775809元"],
    ]).errors.map(e => (e.code, e.row)),
    [("minimum", 1)],
  )
}

///|
test "preserve explicit separators and distinguish units from numeric syntax" {
  let localized : NumericFormat = {
    bare: false,
    decimal: ",",
    group: Some("."),
  }
  assert_eq(
    normalize_physical_number("€−１.２３４,５元", localized),
    Ok("-1234.5"),
  )
  let spacing = { ..localized, group: Some(" "), }
  assert_eq(
    normalize_physical_number("EUR １２ ３４５,６ kr.", spacing),
    Ok("12345.6"),
  )
  let dot = { ..localized, decimal: "．", group: Some(","), }
  assert_eq(normalize_physical_number("﹢９．５元", dot), Ok("+9.5"))
  let strict : NumericFormat = { bare: true, decimal: ".", group: None, }
  assert_eq(
    normalize_physical_number("−９．５", strict),
    Ok("−９．５"),
  )
  for sign in ["−", "－", "﹣", "＋", "﹢"] {
    for option in ["decimalChar", "groupChar"] {
      assert_true(
        parse_table_schema(
          "{\"fields\":[{\"name\":\"v\",\"type\":\"number\",\"bareNumber\":false,\"\{option}\":\"\{sign}\"}]}",
        )
        is Err(_),
      )
    }
  }
}

///|
test "nonnegative integer metadata is checked before floating point rounding" {
  for
    raw in [
      "1.00000000000000000001", "-1e-5000", "1e-5000", "2147483647.00000000001",
      "0.99999999999999999", "-1",
    ] {
    assert_true(
      parse_data_package(
        "{\"resources\":[{\"name\":\"a\",\"path\":\"a.csv\",\"bytes\":\{raw}}]}",
      )
      is Err(_),
    )
    for key in ["minLength", "maxLength"] {
      assert_true(
        parse_table_schema(
          "{\"fields\":[{\"name\":\"v\",\"type\":\"string\",\"constraints\":{\"\{key}\":\{raw}}}]}",
        )
        is Err(_),
      )
    }
  }
  for raw in ["0", "-0.0", "100e-2", "0.002e3", "2147483647"] {
    assert_true(
      parse_table_schema(
        "{\"fields\":[{\"name\":\"v\",\"type\":\"string\",\"constraints\":{\"minLength\":\{raw}}}]}",
      )
      is Ok(_),
    )
    assert_true(
      parse_data_package(
        "{\"resources\":[{\"name\":\"a\",\"path\":\"a.csv\",\"bytes\":\{raw}}]}",
      )
      is Ok(_),
    )
  }
}

///|
test "number tokens remain recognizable with bareNumber disabled" {
  let schema = parse_table_schema(
    (
      #|{"fields":[{"name":"v","type":"number","bareNumber":false}]}
    ),
  ).unwrap()
  let report = schema.validate("a", ["v"], [
    ["NaN"],
    ["Inf"],
    ["-INF"],
    ["Infiniti"],
  ])
  assert_eq(report.errors.map(e => (e.code, e.row)), [("type", 4)])
  assert_eq(report.table.rows[0][0], SpecialNumber("NaN"))
  assert_eq(report.table.rows[1][0], SpecialNumber("INF"))
  assert_eq(report.table.rows[2][0], SpecialNumber("-INF"))
}

///|
test "unit punctuation and numeric signs never silently change the scale" {
  let schema = parse_table_schema(
    (
      #|{"fields":[{"name":"v","type":"number","bareNumber":false}]}
    ),
  ).unwrap()
  let result = schema.validate("a", ["v"], [
    ["Rs．95"],
    ["$．95"],
    ["95-kg"],
    ["95e "],
    ["95e-kg"],
    ["95−kg"],
  ])
  assert_eq(result.table.rows[0][0], NumberValue(95.0))
  assert_eq(result.table.rows[1][0], NumberValue(0.95))
  assert_eq(result.table.rows[2][0], NumberValue(95.0))
  assert_eq(result.errors.map(e => (e.code, e.row)), [
    ("type", 4),
    ("type", 5),
    ("type", 6),
  ])
}

///|
test "plain decimal digits round trip without folding other identifier characters" {
  assert_eq(cast_cell("-𝟡５", Integer, []), cast_cell("-95", Integer, []))
  assert_eq(cast_cell("١.٢e٣", Number, []), cast_cell("1200", Number, []))
  assert_eq(cast_cell("００1", Text, []), Ok(TextValue("００1")))
  assert_eq(cast_cell("９５", Integer, ["９５"]), Ok(Missing))
  for bad in ["９²", "⑤", "１円", "９．５", "９５%"] {
    assert_true(cast_cell(bad, Number, []) is Err(_))
  }
  let schema = parse_table_schema(
    (
      #|{"fields":[{"name":"v","type":"number","groupChar":",","constraints":{"minimum":"１,２３４.５","unique":true}}]}
    ),
  ).unwrap()
  let result = schema.validate("a", ["v"], [
    ["١,٢٣٤.٥٠"],
    ["1234.50"],
    ["१,२३४"],
    ["１,,２３４"],
  ])
  assert_eq(result.errors.map(e => (e.code, e.row)), [
    ("unique", 2),
    ("minimum", 3),
    ("type", 4),
  ])
}
