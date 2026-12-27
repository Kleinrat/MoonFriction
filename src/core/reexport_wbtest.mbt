///|
test "nested CSV controls preserve metadata and outer header and comment policy" {
  let text =
    #|{"resources":[{"name":"ports","path":"ports.csv","encoding":"utf-8-sig","dialect":{"header":false,"commentChar":"#","csv":{"delimiter":"；","escapeChar":"§","doubleQuote":false,"skipInitialSpace":true,"nullSequence":"NA"}},"schema":{"fields":[{"name":"id","type":"integer"},{"name":"label"}]}}]}
  let descriptor = parse_mixed_descriptor(text).unwrap()
  let settings = descriptor.csv_settings("ports").unwrap()
  assert_false(settings.header)
  assert_false(settings.double_quote)
  assert_eq(settings.missing_values([""]), ["", "NA"])
  let data = "# note\r\n1；  \"北§§§\"港\r\n#岸\"\r\n2；  南\r\n"
  let spans = []
  let report = validate_mixed_package(
    descriptor,
    [{ name: "ports", parts: [data], }],
    on_source=(_, row, _, first, last) => spans.push((row, first, last)),
  )
  assert_true(report.errors.is_empty())
  assert_eq(spans, [(0, 1, 1), (1, 2, 3), (2, 4, 4)])
  let decoded = settings.decode("ports", data).unwrap()
  assert_eq(decoded.header, ["1", "北§\"港\r\n#岸"])
  assert_eq(decoded.rows, [["2", "南"]])
  assert_eq(descriptor.original.stringify(), text)
}

///|
test "resolved dialect documents retain CSV controls and exact header matching" {
  let text =
    #|{"resources":[{"name":"ports","path":"a.csv","dialect":"d.json","schema":{"fields":[{"name":"id"},{"name":"label"}]}}]}
  let dialect : Json = {
    "header": true,
    "name": "ports/semicolons",
    "title": "港口表",
    "description": "Exported CSV dialect",
    "caseSensitiveHeader": true,
    "csvddfVersion": 1.2,
    "csv": { "delimiter": ";", "quoteChar": "「", "lineTerminator": "||" },
  }
  let original = dialect.stringify()
  let descriptor = parse_profiled_mixed_descriptor(
    text,
    Map([]),
    Map([("d.json", dialect)]),
  ).unwrap()
  let settings = descriptor.csv_settings("ports").unwrap()
  assert_true(settings.header)
  assert_false(settings.matches_header(["ID", "label"], ["id", "label"]))
  let decoded = settings
    .decode("ports", "id;label||1;「南||岸「||")
    .unwrap()
  assert_eq(decoded.rows, [["1", "南||岸"]])
  assert_eq(dialect.stringify(), original)
}

///|
test "nested CSV controls reject duplicate, conflicting and unsupported declarations" {
  let v2 = "https://datapackage.org/profiles/2.0/tabledialect.json"
  let invalid : Array[Json] = [
    { "name": "", "csv": { "delimiter": ";" } },
    { "name": "bad name", "csv": { "delimiter": ";" } },
    { "title": false, "csv": { "delimiter": ";" } },
    { "description": [], "csv": { "delimiter": ";" } },
    { "csv": { "name": "ports" } },
    { "csv": null },
    { "csv": [] },
    { "csv": "d.json" },
    { "csv": { "delimiter": false } },
    { "csv": { "header": true } },
    { "csv": { "commentChar": "#" } },
    { "csv": { "csv": { "delimiter": ";" } } },
    { "csv": { "skipBlankRows": true } },
    { "csv": { "delimiter": ";" }, "headerRows": [1] },
    { "delimiter": ";", "csv": { "delimiter": ";" } },
    { "csv": { "delimiter": ";" }, "delimiter": "|" },
    { "quoteChar": "'", "csv": { "escapeChar": "§" } },
    { "commentChar": "#", "csv": { "escapeChar": "#" } },
    { "csv": { "quoteChar": "'", "escapeChar": "§" } },
    { "$schema": v2, "csv": { "delimiter": ";" } },
    { "csv": { "$schema": v2 } },
  ]
  for dialect in invalid {
    assert_true(parse_tabular_csv_settings(dialect) is Err(_))
  }
}
