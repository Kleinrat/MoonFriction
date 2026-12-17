///|
test "a resolved string dialect cannot silently degrade to a character dialect" {
  let dialect : Json = { "delimiter": "||", "lineTerminator": "<E>" }
  let text = fixture_descriptor().replaced(
    "\"schema\":",
    "\"dialect\":" + dialect.stringify() + ",\"schema\":",
  )
  let d = parse_descriptor(text).unwrap()
  assert_true(d.csv_dialect("products") is Err(_))
  let s = d.csv_settings("products").unwrap()
  assert_eq(s.delimiter, "||")
  assert_eq(s.line_terminator, Some("<E>"))
  let raw = "\uFEFFid||title<E>1||\"A||B<E>\"\"中\"\"\"<E>2||x|<E>3||<E>4||<E"
  assert_true(input_from_csv("p", raw, dialect=s.dialect) is Err(_))
  let table = s.decode("products", raw).unwrap()
  assert_eq(table.header, ["id", "title"])
  assert_eq(table.rows, [
    ["1", "A||B<E>\"中\""],
    ["2", "x|"],
    ["3", ""],
    ["4", "<E"],
  ])
  assert_true(
    validate_package(d, [
      table,
      s.decode("orders", "product_id<E>1<E>2<E>").unwrap(),
    ]).valid(),
  )
}

///|
test "token fragments, comments, literal newlines and escapes keep physical lines" {
  let s = parse_tabular_csv_settings(
    (
      {
        "delimiter": "||",
        "lineTerminator": "|END|",
        "escapeChar": "!",
        "doubleQuote": false,
        "commentChar": "#",
        "skipInitialSpace": true,
      } : Json),
  ).unwrap()
  let raw = "# skip\"!\r\nline|END|id|| note|END|1|| a!||b!|END|c|END|" +
    "2|| \"x!!\"\"|END|# ignored|END|3|| x\r\ny\rz\n|END|4|| \"a|END|\n#b!\"c\""
  let reader = CsvRecordReader::new(s)
  let records = []
  fn emit(cells : Array[String], first : Int32, last : Int32) -> Bool {
    records.push((cells, first, last))
    true
  }
  for c in raw.iter() {
    assert_true(reader.read(c.to_string(), emit).unwrap())
  }
  assert_true(reader.read("", emit, eof=true).unwrap())
  assert_false(reader.at_boundary)
  assert_eq(records, [
    (["id", "note"], 2, 2),
    (["1", "a||b|END|c"], 2, 2),
    (["2", "x!\""], 2, 2),
    (["3", "x\r\ny\rz\n"], 2, 5),
    (["4", "a|END|\n#b\"c"], 5, 6),
  ])
  assert_eq(
    s.decode("t", raw).unwrap().rows,
    records[1:].to_owned().map(r => r.0),
  )
  assert_true(reader.read("more", emit) is Err(_))
}

///|
test "multi-character separators retain short near matches and record boundaries" {
  for
    (delimiter, ending, raw, expected) in [
      ("🙂", "\r", "a🙂b\r1🙂x\n2🙂\"中\"\r", [["1", "x\n2", "中"]]),
      ("<c>", "<r>", "a<c>b<r>1<c><<r>2<c><", [["1", "<"], ["2", "<"]]),
      ("ababc", "\n\n", "aababcb\n\n1abababcz\n\n", [["1ab", "z"]]),
      ("。|", "終🙂", "a。|b終🙂1。|\"。|\"終🙂", [["1", "。|"]]),
    ] {
    let s = parse_tabular_csv_settings(
      ({ "delimiter": delimiter, "lineTerminator": ending } : Json),
    ).unwrap()
    assert_eq(s.decode("t", raw).unwrap().rows, expected)
  }
  for ending in ["\n", "\r\n"] {
    let s = parse_tabular_csv_settings(
      ({ "delimiter": "::", "lineTerminator": ending } : Json),
    ).unwrap()
    let table = s.decode("t", "a::b\r\nx::\r::\n\n").unwrap()
    assert_eq(table.rows, [["x", ""], ["", ""], [""]])
  }
}

///|
test "strict token errors identify the current record or invalid descriptor" {
  let s = parse_tabular_csv_settings(
    ({ "delimiter": "::", "lineTerminator": ";\n", "escapeChar": "!" } : Json),
  ).unwrap()
  for bad in ["\"end\":", "\"end\";", "\"end\"x", "abc\"", "abc!", "\"open\n"] {
    let spans = []
    let input = "id::v;\n1::\"line\r\nline\";\n2::" + bad
    assert_true(
      s.decode_records("t", input, on_span=(a, b) => spans.push((a, b)))
      is Err(_),
    )
    assert_eq(spans, [(1, 1), (2, 3), (4, 4)])
  }
  let invalid : Array[Json] = [
    { "delimiter": "" },
    { "lineTerminator": "" },
    { "lineTerminator": 42 },
    { "lineTerminator": "\uFEFF" },
    { "delimiter": "a\nb" },
    { "delimiter": "||", "lineTerminator": "|" },
    { "delimiter": "<", "lineTerminator": "<E>" },
    { "delimiter": "||", "lineTerminator": "||" },
    { "lineTerminator": "<!>", "escapeChar": "!" },
    { "delimiter": "a\"b" },
    { "delimiter": "#!", "commentChar": "#" },
    { "lineTerminator": " end", "skipInitialSpace": true },
    { "delimiter": "x".repeat(257) },
  ]
  for dialect in invalid {
    assert_true(parse_tabular_csv_settings(dialect) is Err(_))
  }
}

///|
test "record size accounting covers a delimiter split across chunks" {
  let s = parse_tabular_csv_settings(({ "delimiter": "||" } : Json)).unwrap()
  let reader = CsvRecordReader::new(s)
  let emit = (_cells, _first, _last) => true
  assert_true(reader.read("x|", emit, max_record=2).unwrap())
  assert_true(reader.read("|", emit, max_record=2) is Err(_))
  let stopped = CsvRecordReader::new(s)
  assert_false(stopped.read("x||y\nz||w\n", (_, _, _) => false).unwrap())
  assert_true(stopped.read("", emit, eof=true) is Err(_))
}
