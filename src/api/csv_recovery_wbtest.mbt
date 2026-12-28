///|
test "normalization counts physical lines separately from data rows and excludes valid multiline cells from risk" {
  for
    (suffix, extra) in [
      ("x", 0),
      ("x\r\n", 0),
      ("x\r\n2,y\r\n", 1),
      ("x\r\n\n3,z", 2),
    ] {
    let raw = "a,b\r\n\"first\r\nfield\",\"" + suffix
    let output = []
    let session = open_csv_recovery("raw.csv", part => output.push(part))
    for c in raw.iter() {
      assert_true(push_csv_chunk(session, c.to_string()))
    }
    let report = @json.parse(finish_csv_stream(session))
    guard report is Object(fields) else { fail("Missing CSV audit") }
    assert_eq(
      fields["inputPhysicalLines"],
      Json::number((3 + extra).to_double()),
    )
    assert_eq(fields["outputDataRows"], Json::number(1))
    assert_eq(fields["possibleAbsorbedLines"], Json::number(extra.to_double()))
    assert_eq(fields["possibleRowLoss"], Json::boolean(extra > 0))
    assert_eq(fields.contains("warning"), extra > 0)
    let roundtrip = @core.input_from_csv("raw.csv", output.join("")).unwrap()
    assert_eq(roundtrip.rows, [["first\r\nfield", suffix]])
  }
}

///|
test "clean normalization with recovery enabled has no spurious risk even for empty input" {
  for (text, lines) in [("", 0), ("a,b\r\n", 1), ("a,b\n1,\"x\ry\"", 3)] {
    let session = open_csv_recovery("in.csv", _ => ())
    assert_true(push_csv_chunk(session, text))
    let result = @json.parse(finish_csv_stream(session))
    guard result is Object(fields) else { fail("Missing CSV audit") }
    assert_eq(fields["inputPhysicalLines"], Json::number(lines.to_double()))
    assert_eq(fields["needsReview"], Json::boolean(false))
    assert_eq(fields["possibleRowLoss"], Json::boolean(false))
  }
}

///|
test "batch and disk warnings preserve paths for repeated repaired headers" {
  let doc =
    #|{"resources":[{"name":"items","path":["one.csv","two.csv"],"schema":{"fields":[{"name":"id"}]}}]}
  let parts = ["\"i\"d\r\n1\r\n", "\"i\"d\n2\n"]
  let inputs : Json = [{ "name": "items", "parts": @json.to_json(parts) }]
  let batch = @json.parse(
    validate_reference_tables_json(doc, "{}", "{}", inputs.stringify()),
  )
  let disk = open_reference_disk_plan(doc)
  for index, text in parts {
    let session = open_disk_csv(disk, 0, index, index, "{}", 128, _ => (), (
      _,
      _,
      _,
      _,
    ) => ())
    assert_true(push_csv_chunk(session, text))
    assert_true(
      @json.parse(finish_csv_stream(session)) is Object({ "ok": True, .. }),
    )
  }
  let warnings = @json.parse(
    disk_plan_warnings(disk, "[\"one.csv\",\"two.csv\"]"),
  )
  guard batch is Object(a) && warnings is Object(b) else {
    fail("Missing validation report")
  }
  assert_eq(a["warnings"], b["warnings"])
  assert_eq(a["csvRecovery"], b["csvRecovery"])
  assert_true(
    a["warnings"]
    is Array(
      [
        {
          "row": Number(0, ..),
          "source": { "path": String("one.csv"), .. },
          ..
        },
        {
          "row": Number(0, ..),
          "source": { "path": String("two.csv"), .. },
          ..
        },
      ],
    ),
  )
}
