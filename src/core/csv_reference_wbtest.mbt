///|
test "CSV quote recovery needs the explicit reference policy and preserves the exact Python reader values" {
  let doc =
    #|{"resources":[{"name":"items","path":["a.csv","b.csv"],"schema":{"fields":[{"name":"id","type":"integer"},{"name":"note","type":"string"}]}}]}
  let descriptor = FieldPolicy::Reference5.parse_mixed_descriptor(doc).unwrap()
  for ending in ["\r", "\n", "\r\n"] {
    let head = "id,note" + ending
    let embedded = "甲" + ending + "3,乙" + ending
    let inputs : Array[TabularResourceInput] = [
      {
        name: "items",
        parts: [head + "1,\"A\"\"B\"tail" + ending, head + "2,\"" + embedded],
      },
    ]
    for policy in [FieldPolicy::StrictV1, FieldPolicy::Frictionless5] {
      let warnings = ImportWarnings::new()
      let strict = validate_mixed_package(
        descriptor,
        inputs,
        warnings~,
        policy~,
      )
      assert_eq(strict.errors.map(e => e.code), ["csv"])
      assert_eq(warnings.count(), 0L)
      assert_eq(warnings.csv_recovery(), None)
    }
    let warnings = ImportWarnings::new()
    let report = validate_mixed_package(
      descriptor,
      inputs,
      warnings~,
      policy=Reference5,
    )
    assert_true(report.valid())
    assert_eq(report.tables[0].rows, [
      [IntegerValue(1L), TextValue("A\"Btail")],
      [IntegerValue(2L), TextValue(embedded)],
    ])
    assert_eq(warnings.examples().map(w => (w.0.code, w.0.field, w.0.row)), [
      ("csv-trailing-text", "note", 1),
      ("csv-unclosed-quote", "note", 2),
    ])
    let locations = warnings.examples().map(w => w.1.unwrap())
    assert_eq(locations, [
      { row: 1, file: 0, start_line: 2, end_line: 2, },
      { row: 2, file: 1, start_line: 2, end_line: 3, },
    ])
    assert_eq(warnings.csv_warning_path("items", 1), Some("b.csv"))
    let summary = warnings.csv_recovery().unwrap()
    assert_eq(prop(summary, "inputPhysicalLines"), Json::number(5))
    assert_eq(prop(summary, "outputDataRows"), Json::number(2))
    assert_eq(prop(summary, "possibleAbsorbedLines"), Json::number(1))
    assert_eq(prop(summary, "possibleRowLoss"), Json::boolean(true))
    assert_true(prop(summary, "warning") is String(_))
  }
}

///|
test "reference quoting retains field and width validation and rejects stray quotes" {
  let doc =
    #|{"resources":[{"name":"t","path":"data.csv","dialect":{"header":false,"delimiter":";"},"schema":{"fields":[{"name":"id","type":"integer"},{"name":"v","type":"string"}]}}]}
  let d = FieldPolicy::Reference5.parse_mixed_descriptor(doc).unwrap()
  for
    (text, code) in [
      ("1;a\"b", "csv"),
      ("1;\"a\"b;extra", "row-width"),
      ("\"1\"a;ok", "type"),
    ] {
    let result = validate_mixed_package(
      d,
      [{ name: "t", parts: [text], }],
      policy=Reference5,
    )
    assert_eq(result.errors.map(e => e.code), [code])
  }
  let warnings = ImportWarnings::new()
  let result = validate_mixed_package(
    d,
    [{ name: "t", parts: ["1;\"a\"b\r\n2;\"c"], }],
    policy=Reference5,
    warnings~,
  )
  assert_true(result.valid())
  assert_eq(warnings.examples().map(w => w.0.row), [1, 2])
  assert_eq(
    prop(warnings.csv_recovery().unwrap(), "outputDataRows"),
    Json::number(2),
  )
}

///|
test "external reference reader keeps the quote audit when the sample limit is reached" {
  let doc =
    #|{"resources":[{"name":"items","path":"x.csv","schema":{"fields":[{"name":"id"},{"name":"note"}]}}]}
  let descriptor = FieldPolicy::Reference5.parse_mixed_descriptor(doc).unwrap()
  let settings = descriptor.csv_settings("items").unwrap()
  let text = "id,note\r\n" + "1,\"a\"b\r\n".repeat(100) + "2,\"open\r\n3,y\r\n"
  let strict = ExternalPlan::new(descriptor).unwrap()
  let emit = (_, _, _) => true
  assert_true(
    strict.reference_reader(0, 2, 7, settings).read(text, emit, eof=true)
    is Err(_),
  )
  let plan = ExternalPlan::new(descriptor, policy=Reference5).unwrap()
  let reader = plan.reference_reader(0, 2, 7, settings)
  for c in text.iter() {
    assert_true(reader.read(c.to_string(), emit).unwrap())
  }
  assert_true(reader.read("", emit, eof=true).unwrap())
  assert_eq(plan.warnings.count(), 101L)
  let samples = plan.warnings.examples()
  assert_eq(samples.length(), 100)
  assert_eq(
    samples[0].1,
    Some({ row: 8, file: 2, start_line: 2, end_line: 2, }),
  )
  let summary = plan.warnings.csv_recovery().unwrap()
  assert_eq(prop(summary, "repairCount"), Json::number(101))
  assert_eq(prop(summary, "inputPhysicalLines"), Json::number(103))
  assert_eq(prop(summary, "outputDataRows"), Json::number(101))
  assert_eq(prop(summary, "possibleRowLoss"), Json::boolean(true))
}

///|
test "an incomplete or oversized CSV part never claims completed recovery counts" {
  let doc =
    #|{"resources":[{"name":"items","path":"x.csv","schema":{"fields":[{"name":"note"}]}}]}
  let descriptor = FieldPolicy::Reference5.parse_mixed_descriptor(doc).unwrap()
  let settings = descriptor.csv_settings("items").unwrap()
  let plan = ExternalPlan::new(descriptor, policy=Reference5).unwrap()
  let reader = plan.reference_reader(0, 0, 0, settings)
  assert_true(
    reader.read(
      "note\n\"a\"b\n\"very long",
      (_, _, _) => true,
      max_record=6,
      eof=true,
    )
    is Err(_),
  )
  let summary = plan.warnings.csv_recovery().unwrap()
  assert_eq(prop(summary, "complete"), Json::boolean(false))
  assert_eq(prop(summary, "outputDataRows"), Json::number(0))
}

///|
test "a later quote in a recovered suffix is literal only in that field under the reference policy" {
  let doc =
    #|{"resources":[{"name":"t","path":"x.csv","schema":{"fields":[{"name":"v"},{"name":"w"}]}}]}
  let d = FieldPolicy::Reference5.parse_mixed_descriptor(doc).unwrap()
  let raw = "v,w\n\"a\"b\"c,\"d\"\n"
  let warnings = ImportWarnings::new()
  let result = validate_mixed_package(
    d,
    [{ name: "t", parts: [raw], }],
    policy=Reference5,
    warnings~,
  )
  assert_eq(result.tables[0].rows, [[TextValue("ab\"c"), TextValue("d")]])
  assert_eq(warnings.count(), 1L)
  let bad = validate_mixed_package(
    d,
    [{ name: "t", parts: ["v,w\n\"a\"b\"c,d\"e"], }],
    policy=Reference5,
  )
  assert_eq(bad.errors.map(e => e.code), ["csv"])
  let normalizer = CsvRecordReader::recovering((_, _, _, _) => ())
  assert_true(normalizer.read(raw, (_, _, _) => true, eof=true) is Err(_))
}
