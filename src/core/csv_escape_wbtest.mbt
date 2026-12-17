///|
test "escaped and default exports agree on literal backslashes followed by spaces" {
  let escaped = parse_tabular_csv_settings(
    ({ "escapeChar": "\\", "doubleQuote": false } : Json),
  ).unwrap()
  let ordinary = parse_tabular_csv_settings(Json::null()).unwrap()
  let a = ordinary
    .decode("titles", "id,title\r\n1,Act \\ Intermezzo\r\n2,\"A, B \\ C\"\r\n")
    .unwrap()
  let b = escaped
    .decode(
      "titles", "id,title\r\n1,Act \\\\ Intermezzo\r\n2,\"A, B \\\\ C\"\r\n",
    )
    .unwrap()
  assert_eq(a.rows, [["1", "Act \\ Intermezzo"], ["2", "A, B \\ C"]])
  assert_eq(b.rows, a.rows)
}

///|
test "escaped newlines preserve source spans, comments and CRLF boundaries" {
  let spans = []
  let t = csv_input(
    "files",
    "id\r\nx\\\r\n# ignore\r\nu\\\n#v\np\\\rq\n\"q\\\r\nz\"\n",
    default_csv_dialect(),
    Some('#'),
    false,
    escape=Some('\\'),
    on_span=(first, last) => spans.push((first, last)),
  ).unwrap()
  assert_eq(t.rows, [["x\r"], ["u\n#v"], ["p\rq"], ["q\r\nz"]])
  assert_eq(spans, [(1, 1), (2, 2), (4, 5), (6, 7), (8, 9)])
}

///|
test "escape and doubleQuote policies preserve characters and reject unfinished framing" {
  let settings = parse_tabular_csv_settings(({ "escapeChar": "\\" } : Json)).unwrap()
  let t = settings
    .decode("values", "h\na\\,b\nc\\🙂\\Q\n\"d\"\"e\\\"f\"\n")
    .unwrap()
  assert_eq(t.rows, [["a,b"], ["c🙂Q"], ["d\"e\"f"]])
  let single = parse_tabular_csv_settings(({ "doubleQuote": false } : Json)).unwrap()
  let undoubled = single.decode("values", "h\n\"x,y\"").unwrap()
  assert_eq(undoubled.rows, [["x,y"]])
  let off = parse_tabular_csv_settings(
    ({ "escapeChar": "\\", "doubleQuote": false } : Json),
  ).unwrap()
  for
    invalid in [
      "h\ntrail\\", "h\n\"open\\", "h\n\"end\"\\,", "h\n\"one\"\"two\"", "h\nabc\"q\"",
    ] {
    assert_true(off.decode("values", invalid) is Err(_))
  }
  let space = parse_tabular_csv_settings(
    ({ "escapeChar": " ", "skipInitialSpace": true } : Json),
  ).unwrap()
  assert_eq(space.decode("v", "id,text\n1, ,A\n").unwrap().rows, [["1", ",A"]])
}

///|
test "descriptor dialect and public decoder retain escape settings without changing CsvDialect" {
  let old : CsvDialect = { delimiter: '|', quote_char: '~', }
  assert_true(old.supported())
  let dialect : Json = {
    "delimiter": "|",
    "escapeChar": "!",
    "doubleQuote": false,
  }
  let text = fixture_descriptor().replaced(
    "\"schema\":",
    "\"dialect\":" + dialect.stringify() + ",\"schema\":",
  )
  let desc = parse_descriptor(text).unwrap()
  let settings = desc.csv_settings("products").unwrap()
  assert_eq(settings.escape, Some('!'))
  assert_false(settings.double_quote)
  assert_eq(settings.decode("products", "id|title\n1|x!|y").unwrap().rows, [
    ["1", "x|y"],
  ])
  assert_true(desc.csv_dialect("products") is Err(_))
  let invalid : Array[Json] = [
    { "escapeChar": "" },
    { "escapeChar": "xx" },
    { "escapeChar": "🙂" },
    { "escapeChar": "\n" },
    { "escapeChar": true },
    { "doubleQuote": "false" },
    { "escapeChar": "!", "quoteChar": "'" },
    { "escapeChar": "," },
    { "escapeChar": "\"" },
    { "escapeChar": "!", "commentChar": "!" },
  ]
  for config in invalid {
    assert_true(parse_tabular_csv_settings(config) is Err(_))
  }
}

///|
test "removing comments between CR and a blank LF preserves records and spans" {
  for comments in ["# one\n", "# one\r\n# two\n"] {
    let spans = []
    let table = csv_input(
      "t",
      "v\nx\r" + comments + "\n\\y",
      default_csv_dialect(),
      Some('#'),
      false,
      escape=Some('\\'),
      on_span=(first, last) => spans.push((first, last)),
    ).unwrap()
    assert_eq(table.rows, [["x"], [""], ["y"]])
    let empty_line = if comments == "# one\n" { 4 } else { 5 }
    assert_eq(spans, [
      (1, 1),
      (2, 2),
      (empty_line, empty_line),
      (empty_line + 1, empty_line + 1),
    ])
  }
}

///|
test "paired escape before a final literal quote keeps strict closing boundaries" {
  let settings = parse_tabular_csv_settings(
    ({ "escapeChar": "~", "doubleQuote": false } : Json),
  ).unwrap()
  let input = "id,title\r\n1,\"a,b~~\"\"\r\n2,\"a,b~~~\"\"\r\n3,\"a,b~~\""
  assert_eq(settings.decode("s", input).unwrap().rows, [
    ["1", "a,b~\""],
    ["2", "a,b~\""],
    ["3", "a,b~"],
  ])
  for
    bad in [
      "\"a~~\"\"x", "\"a~~\"\"\"", "\"a~~x\"\"", "\"a\"\"b\"", "\"a~~\",\"x\"\"",
    ] {
    let data = "id,title\n1," + bad
    assert_true(settings.decode("s", data) is Err(_))
  }
}
