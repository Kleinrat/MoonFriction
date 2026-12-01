///|
test "normalization streams every physical record and preserves tokens across chunks" {
  let chunks = []
  let dialect = (
    {
      "delimiter": "|",
      "escapeChar": "!",
      "doubleQuote": false,
      "skipInitialSpace": true,
      "commentChar": "#",
      "nullSequence": "NA",
    } : Json).stringify()
  let session = open_csv_normalizer("input.csv", dialect, part => {
    chunks.push(part)
  })
  for
    part in [
      "# skip!\r", "\nId| Note\r", "\n001| \"x!", "\"y\r", "\nz\"\n NA | NA",
    ] {
    assert_true(push_csv_chunk(session, part))
  }
  let report = @json.parse(finish_csv_stream(session))
  assert_eq(chunks, ["Id,Note\r\n", "001,\"x\"\"y\r\nz\"\r\n", " NA ,NA\r\n"])
  assert_eq(
    report,
    (
      { "ok": true, "complete": true, "records": 3, "rows": 2, "columns": 2 } :
      Json),
  )
}

///|
test "normalization distinguishes zero records from empty fields with either header setting" {
  for header in [true, false] {
    let dialect = ({ "header": header, "commentChar": "#" } : Json).stringify()
    for
      (text, record_count, encoded) in [
        ("", 0, ""),
        ("# only", 0, ""),
        ("\r\n", 1, "\"\"\r\n"),
        ("\"\"", 1, "\"\"\r\n"),
      ] {
      let out = StringBuilder()
      let session = open_csv_normalizer("input.csv", dialect, s => {
        out.write_string(s)
      })
      assert_true(push_csv_chunk(session, text))
      let report = @json.parse(finish_csv_stream(session))
      let rows = if header { 0 } else { record_count }
      assert_eq(
        report,
        (
          {
            "ok": true,
            "complete": true,
            "records": record_count,
            "rows": rows,
            "columns": record_count,
          } : Json),
      )
      assert_eq(out.to_string(), encoded)
    }
  }
}

///|
test "source-leading literal BOM is data after host UTF-8 decoding" {
  let out = []
  let session = open_csv_normalizer("headerless.csv", "{\"header\":false}", chunk => {
    out.push(chunk)
  })
  assert_true(push_csv_chunk(session, "\uFEFF001\r"))
  assert_true(push_csv_chunk(session, "\n002"))
  assert_eq(
    @json.parse(finish_csv_stream(session)),
    (
      { "ok": true, "complete": true, "records": 2, "rows": 2, "columns": 1 } :
      Json),
  )
  assert_eq(out, ["\"\uFEFF001\"\r\n", "002\r\n"])
}

///|
test "ragged and malformed records have physical locations and do not reach the sink" {
  let out = []
  let session = open_csv_normalizer("input.csv", "{}", part => out.push(part))
  assert_true(push_csv_chunk(session, "x,y\r\n1,2\n\"a\n"))
  assert_false(push_csv_chunk(session, "b\"\r\n"))
  let report = @json.parse(finish_csv_stream(session))
  assert_eq(
    report,
    (
      {
        "ok": false,
        "complete": false,
        "rows": 1,
        "errors": [
          {
            "code": "row-width",
            "resource": "input.csv",
            "row": 2,
            "field": "",
            "message": "Expected 2 fields, found 1",
            "source": { "path": "input.csv", "startLine": 3, "endLine": 4 },
          },
        ],
      } : Json),
  )
  assert_eq(out, ["x,y\r\n", "1,2\r\n"])
  let invalid = open_csv_normalizer("broken", "{}", part => out.push(part))
  assert_true(push_csv_chunk(invalid, "\"unfinished"))
  let failure = @json.parse(finish_csv_stream(invalid))
  assert_true(
    failure
    is Object(
      {
        "complete": False,
        "errors": Array([{ "code": String("csv"), .. }]),
        ..
      },
    ),
  )
  assert_eq(out.length(), 2)
}
