///|
test "missing markers are exact and run before conversion" {
  assert_eq(cast_cell("NA", Integer, ["NA"]), Ok(Missing))
  assert_eq(cast_cell("", Text, []), Ok(TextValue("")))
  assert_eq(cast_cell("", Text, [""]), Ok(Missing))
  assert_true(cast_cell(" NA ", Integer, ["NA"]) is Err(_))
}

///|
test "integer lexical rules and arbitrary precision" {
  assert_eq(cast_cell("001", Integer, []), Ok(IntegerValue(1L)))
  assert_eq(cast_cell("-3", Integer, []), Ok(IntegerValue(-3L)))
  assert_true(
    cast_cell("9223372036854775808", Integer, []) is Ok(BigIntegerValue(_)),
  )
  for raw in [" 1", "1 "] {
    assert_eq(cast_cell(raw, Integer, []), Ok(IntegerValue(1L)))
  }
  for raw in ["", "1.5", "1e2", " 1 0", "+ 1", "0x10"] {
    assert_true(cast_cell(raw, Integer, []) is Err(_))
  }
}

///|
test "finite decimal values and invalid lexical forms" {
  assert_eq(cast_cell("1.25e2", Number, []), Ok(NumberValue(125.0)))
  assert_eq(cast_cell("NaN", Number, []), Ok(SpecialNumber("NaN")))
  assert_true(cast_cell("1e9999", Number, []) is Ok(ExactNumberValue(_)))
  for raw in ["Infinity", "1,000", " ", "1.2.3", "1e"] {
    assert_true(cast_cell(raw, Number, []) is Err(_))
  }
}

///|
test "default boolean physical representations" {
  for raw in ["true", "True", "TRUE", "1"] {
    assert_eq(cast_cell(raw, Boolean, []), Ok(BooleanValue(true)))
  }
  for raw in ["false", "False", "FALSE", "0"] {
    assert_eq(cast_cell(raw, Boolean, []), Ok(BooleanValue(false)))
  }
  for raw in ["yes", "FALSE ", "2"] {
    assert_true(cast_cell(raw, Boolean, []) is Err(_))
  }
}

///|
test "empty string can be valid required text when not a missing marker" {
  let f = { ..field("name", Text), required: true, }
  assert_true(
    validate_table("t", [f], ["name"], [[""]], missing_values=[]).valid(),
  )
  assert_eq(
    validate_table("t", [f], ["name"], [[""]]).errors[0].code,
    "required",
  )
}

///|
test "header and width errors are distinct from type errors" {
  let fields = [field("id", Integer)]
  assert_eq(
    validate_table("t", fields, ["other"], [["1"]]).errors[0].code,
    "header",
  )
  assert_eq(
    validate_table("t", fields, ["id"], [["1", "2"]]).errors[0].code,
    "row-width",
  )
  assert_eq(
    validate_table("t", fields, ["id"], [["oops"]]).errors[0].code,
    "type",
  )
}

///|
test "uniqueness compares converted values" {
  let f = { ..field("id", Integer), unique: true, }
  let r = validate_table("t", [f], ["id"], [["1"], ["01"], [""], [""]])
  assert_eq(r.errors.length(), 1)
  assert_eq(r.errors[0].code, "unique")
  assert_eq(r.errors[0].row, 2)
}

///|
test "numeric limits and Unicode scalar text length" {
  let fields = [
    { ..field("n", Number), minimum: Some(0.0), maximum: Some(10.0), },
    { ..field("s", Text), max_length: Some(2), },
  ]
  let r = validate_table("t", fields, ["n", "s"], [
    ["-1", "你好🙂"],
    ["11", "好🙂"],
  ])
  assert_eq(r.errors.length(), 3)
  assert_eq(r.errors[0].code, "minimum")
  assert_eq(r.errors[1].code, "maxLength")
  assert_eq(r.errors[2].code, "maximum")
}

///|
test "descriptor-like field errors stop row processing" {
  assert_false(
    validate_table("t", [field("x", Text), field("x", Text)], ["x", "x"], []).valid(),
  )
  assert_false(
    validate_table(
      "t",
      [{ ..field("x", Number), minimum: Some(5.0), maximum: Some(1.0), }],
      ["x"],
      [],
    ).valid(),
  )
}

///|
test "composite primary keys detect typed duplicates and null" {
  let t = validate_table(
      "t",
      [field("a", Integer), field("b", Text)],
      ["a", "b"],
      [["1", "x"], ["01", "x"], ["", "z"]],
    ).table
  let errors = validate_primary_key(t, ["a", "b"])
  assert_eq(errors.length(), 2)
  assert_eq(errors[0].code, "primary-key-duplicate")
  assert_eq(errors[1].code, "primary-key-null")
}

///|
test "foreign key typed joins allow missing keys" {
  let a = validate_table("orders", [field("product", Integer)], ["product"], [
      ["01"],
      ["2"],
      [""],
    ]).table
  let b = validate_table("products", [field("id", Integer)], ["id"], [["1"]]).table
  let errors = validate_foreign_key(a, ["product"], b, ["id"])
  assert_eq(errors.length(), 1)
  assert_eq(errors[0].row, 2)
}

///|
test "key definition errors never become success" {
  let t = validate_table("t", [field("id", Integer)], ["id"], [["1"]]).table
  assert_eq(validate_primary_key(t, ["bad"])[0].code, "primary-key-schema")
  assert_eq(validate_primary_key(t, ["id", "id"])[0].code, "primary-key-schema")
  assert_eq(
    validate_foreign_key(t, ["id"], t, [])[0].code,
    "foreign-key-schema",
  )
}

///|
test "wide integer bounds cannot silently round to a passing Double comparison" {
  let f = { ..field("n", Integer), maximum: Some(9007199254740992.0), }
  let r = validate_table("t", [f], ["n"], [["9007199254740993"]])
  assert_false(r.valid())
  assert_eq(r.errors[0].code, "unsupported-range")
}

///|
test "public typed field API enforces applicable constraints and finite bounds" {
  let f = { ..field("v", Text), minimum: Some(0.0), }
  assert_false(validate_table("t", [f], ["v"], [["a"]]).valid())
  let text = { ..field("v", Text), min_length: Some(4), max_length: Some(1), }
  assert_false(validate_table("t", [text], ["v"], []).valid())
}

///|
test "cross type foreign key comparisons are explicitly unsupported" {
  let a = validate_table("a", [field("id", Integer)], ["id"], [["1"]]).table
  let b = validate_table("b", [field("id", Number)], ["id"], [["1.0"]]).table
  assert_eq(validate_foreign_key(a, ["id"], b, ["id"])[0].code, "unsupported")
}

///|
test "explicit positive signs work in supported numeric lexemes" {
  assert_eq(cast_cell("+42", Integer, []), Ok(IntegerValue(42L)))
  assert_eq(cast_cell("+1.5", Number, []), Ok(NumberValue(1.5)))
}

///|
test "reference snapshot is reusable and independent of later table mutations" {
  let fields = [field("site", Text), field("sku", Integer)]
  let target = validate_table("catalog", fields, ["site", "sku"], [
      ["a", "01"],
      ["a", "1"],
      ["b", "2"],
    ]).table
  let index = ForeignKeyIndex::new(target, ["site", "sku"]).unwrap()
  target.rows[0][1] = IntegerValue(9L)
  target.rows[1][1] = IntegerValue(9L)
  let source = validate_table("shipments", fields, ["site", "sku"], [
      ["a", "1"],
      ["a", "9"],
      ["a", "2"],
      ["", "3"],
    ]).table
  assert_eq(index.validate(source, ["site", "sku"]).map(e => e.row), [2, 3])
  assert_eq(
    validate_foreign_key(source, ["site", "sku"], target, ["site", "sku"]).map(e => {
      e.row
    }),
    [1, 3],
  )
  assert_eq(index.validate(source, ["sku", "site"])[0].code, "unsupported")
  assert_eq(index.validate(source, ["site"])[0].code, "foreign-key-schema")
  assert_eq(
    index.validate(source, ["site", "typo"])[0].code,
    "foreign-key-schema",
  )
  assert_eq(
    ForeignKeyIndex::new({ ..target, rows: [[]], }, ["site", "sku"]).unwrap_err().code,
    "invalid-table",
  )
}

///|
test "structured key hashing preserves tuple boundaries and numeric signed zero" {
  let fields = [field("a", Text), field("b", Text)]
  let target = validate_table("p", fields, ["a", "b"], [
      ["x|y", "z"],
      ["ab", "c"],
    ]).table
  let source = validate_table("s", fields, ["a", "b"], [
      ["x", "y|z"],
      ["a", "bc"],
      ["ab", "c"],
    ]).table
  assert_eq(
    validate_foreign_key(source, ["a", "b"], target, ["a", "b"]).map(e => e.row),
    [1, 2],
  )
  let zero : Table = {
    name: "zero",
    fields: [field("v", Number)],
    rows: [[NumberValue(-0.0)]],
  }
  let index = ForeignKeyIndex::new(zero, ["v"]).unwrap()
  assert_eq(
    index
    .validate({ ..zero, rows: [[NumberValue(0.0)], []], }, ["v"])
    .map(e => e.code),
    ["invalid-table"],
  )
}

///|
test "relationship cache distinguishes order, resource and validation call" {
  let fields = [field("x", Text), field("y", Text)]
  let names = ["x", "y"]
  let reverse = ["y", "x"]
  let source = validate_table("src", fields, names, [["a", "b"]]).table
  let left = { ..source, name: "left", }
  let right = validate_table("right", fields, names, [["b", "a"]]).table
  let cache = Some(Map([]))
  assert_true(check_foreign_key(source, names, left, names, cache).is_empty())
  assert_true(
    check_foreign_key(source, names, left, reverse, cache).length() == 1,
  )
  assert_true(
    check_foreign_key(source, names, right, names, cache).length() == 1,
  )
  assert_true(
    check_foreign_key(source, names, right, reverse, cache).is_empty(),
  )
  let changed = { ..left, rows: [], }
  assert_eq(validate_foreign_key(source, names, changed, names).length(), 1)
}
