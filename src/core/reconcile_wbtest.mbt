///|
test "lookup counts detail, duplicate rows and unused distinct identifiers separately" {
  let master = LookupTable::from_csv(
    "台账", "id,n\r\n001,x\r\n002,\"a\r\nb\"\r\n002,c\r\n002,d\r\n003,e\r\n,missing",
  ).unwrap()
  let detail = LookupTable::from_csv("借用", "ref\n001\n002\n1\n\"\"\n002").unwrap()
  let report = reconcile_tables(master, ["id"], detail, ["ref"], max_examples=1).unwrap()
  assert_eq((report.master_rows, report.detail_rows, report.matched), (6, 5, 1))
  assert_eq(report.missing_reference.count, 1)
  assert_eq(report.missing_reference.examples[0].key, ["1"])
  assert_eq(report.ambiguous_reference.count, 2)
  assert_eq(report.ambiguous_reference.examples.length(), 1)
  assert_eq(report.ambiguous_reference.examples[0].master_lines, [
    (3, 4),
    (5, 5),
  ])
  assert_eq(report.duplicate_master.count, 2)
  assert_eq(report.duplicate_master.examples[0].lines, (5, 5))
  assert_eq(report.empty_reference.count, 1)
  assert_eq(report.empty_master.count, 1)
  assert_eq(report.unused_master_keys.examples[0].key, ["003"])
}

///|
test "tuple keys preserve punctuation, Unicode, case, spaces and component boundaries" {
  let master = LookupTable::from_csv(
    "M", "a,b\nA|B,c\nA,B|c\n中,01\n x,y\n X,y\n,x",
  ).unwrap()
  let detail = LookupTable::from_csv(
    "D", "y,x\nc,A|B\nB|c,A\n1,中\ny, x\ny,x\nx,",
  ).unwrap()
  let r = reconcile_tables(
    master,
    ["a", "b"],
    detail,
    ["x", "y"],
    max_examples=0,
  ).unwrap()
  assert_eq(r.matched, 3)
  assert_eq(r.missing_reference.count, 2)
  assert_eq(r.empty_reference.count, 1)
  assert_eq(r.unused_master_keys.count, 2)
  assert_eq(r.missing_reference.examples, [])
}

///|
test "bad CSV or key choices fail before reporting, header-only tables work" {
  for csv in ["", "a,a\n1,2", "a, \n1,2", "a,b\n1", "a,b\n1,\"unfinished"] {
    assert_true(LookupTable::from_csv("bad", csv) is Err(_))
  }
  let table = LookupTable::from_csv("empty", "\uFEFFa,b\r\n").unwrap()
  let names = table.columns()
  names[0] = "different"
  assert_eq(table.columns(), ["a", "b"])
  for
    (left, right) in [
      ([], []),
      (["a"], ["b", "a"]),
      (["z"], ["a"]),
      (["a", "a"], ["a", "b"]),
    ] {
    assert_true(reconcile_tables(table, left, table, right) is Err(_))
  }
  assert_true(
    reconcile_tables(table, ["a"], table, ["a"], max_examples=-1) is Err(_),
  )
  assert_eq(reconcile_tables(table, ["a"], table, ["b"]).unwrap().matched, 0)
}

///|
test "optional boundary whitespace preserves raw tuple evidence, leading zeros and case" {
  let master = LookupTable::from_csv(
    "master", "id,zone\n001,A\n 001 ,A\n1,A\nX,A\nu, x y ",
  ).unwrap()
  let detail = LookupTable::from_csv(
    "detail", "ref,z\n001 ,A\n1,A\nx,A\n\t ,A\nu,x y\n001,A\n１,A",
  ).unwrap()
  let preview = detail.preview_keys(["ref", "z"]).unwrap()
  assert_eq(preview.examples[0], ["001 ", "A"])
  assert_eq(preview.whitespace_rows, 2)
  assert_true(detail.preview_keys(["ref", "ref"]) is Err(_))
  let strict = reconcile_tables(master, ["id", "zone"], detail, ["ref", "z"]).unwrap()
  assert_eq(strict.matched, 2)
  let r = reconcile_tables(
    master,
    ["id", "zone"],
    detail,
    ["ref", "z"],
    trim_keys=true,
  ).unwrap()
  assert_eq(r.matched, 2)
  assert_eq(r.empty_reference.count, 1)
  assert_eq(r.ambiguous_reference.count, 2)
  assert_eq(r.ambiguous_reference.examples[0].key, ["001 ", "A"])
  assert_eq(r.duplicate_master.examples[0].key, [" 001 ", "A"])
  assert_eq(r.ambiguous_reference.examples[0].master_lines, [(2, 2), (3, 3)])
  assert_eq(r.missing_reference.count, 2)
  assert_eq(
    reconcile_tables(master, ["id", "zone"], detail, ["ref", "z"]).unwrap(),
    strict,
  )
}

///|
test "whitespace-only Unicode keys count once per row and do not match" {
  let master = LookupTable::from_csv("m", "a,b\n01,A\n\u00A0,\u3000").unwrap()
  let detail = LookupTable::from_csv("d", "c,d\n\u300001\u00A0,\tA \n\u202F,A").unwrap()
  assert_eq(master.preview_keys(["a", "b"]).unwrap().whitespace_rows, 1)
  assert_eq(detail.preview_keys(["c", "d"]).unwrap().whitespace_rows, 2)
  let r = reconcile_tables(
    master,
    ["a", "b"],
    detail,
    ["c", "d"],
    trim_keys=true,
  ).unwrap()
  assert_eq(r.matched, 1)
  assert_eq(r.empty_master.count, 1)
  assert_eq(r.empty_reference.count, 1)
}

///|
test "SARIF locates composite-key evidence without exporting identifiers or rows" {
  let master = LookupTable::from_csv(
    "master", "id,site,label\r\n\"私有,#\",A,\"private-note\r\ncontinued\"\r\n\" 私有,# \",A,later",
  ).unwrap()
  let detail = LookupTable::from_csv(
    "detail", "zone,ref,note\nA,\"私有,#\",\"notes\ncontinued\"",
  ).unwrap()
  let (log, clean) = reconcile_issue_sarif(
    master,
    ["id", "site"],
    detail,
    ["ref", "zone"],
    master_uri="data/%23master%20log.csv",
    detail_uri="data/detail.csv",
    trim_keys=true,
  ).unwrap()
  assert_false(clean)
  assert_false(log.stringify().contains("私有"))
  assert_false(log.stringify().contains("private-note"))
  guard prop(log, "runs") is Array([run]) else {
    fail("Expected a single SARIF run")
  }
  guard prop(run, "results") is Array([duplicate, ambiguous]) else {
    fail("Expected both findings")
  }
  assert_eq(
    prop(duplicate, "ruleId"),
    Json::string("reconcile.duplicate_master"),
  )
  assert_eq(
    prop(ambiguous, "ruleId"),
    Json::string("reconcile.ambiguous_reference"),
  )
  guard prop(ambiguous, "locations") is Array([primary]) &&
    prop(ambiguous, "relatedLocations") is Array([first, second]) else {
    fail("Missing source evidence")
  }
  let master_location : Json = {
    "uri": "data/%23master%20log.csv",
    "uriBaseId": "%SRCROOT%",
  }
  assert_eq(
    prop(first, "physicalLocation"),
    (
      {
        "artifactLocation": master_location,
        "region": { "startLine": 2, "endLine": 3 },
      } : Json),
  )
  assert_eq(
    prop(second, "physicalLocation"),
    (
      {
        "artifactLocation": master_location,
        "region": { "startLine": 4, "endLine": 4 },
      } : Json),
  )
  assert_eq(
    prop(primary, "physicalLocation"),
    (
      {
        "artifactLocation": {
          "uri": "data/detail.csv",
          "uriBaseId": "%SRCROOT%",
        },
        "region": { "startLine": 2, "endLine": 3 },
      } : Json),
  )
}

///|
test "clean reconciliation exports an empty SARIF results array and checks artifact URIs" {
  let table = LookupTable::from_csv("ledger", "key\r\n001\r\n002").unwrap()
  let (log, clean) = reconcile_issue_sarif(
    table,
    ["key"],
    table,
    ["key"],
    master_uri="file:///master.csv",
    detail_uri="file:///detail.csv",
  ).unwrap()
  assert_true(clean)
  guard prop(log, "runs") is Array([run]) else {
    fail("Expected a single SARIF run")
  }
  assert_eq(prop(run, "results"), Json::array([]))
  assert_eq(prop(run, "originalUriBaseIds"), Json::null())
  for
    invalid in [
      "", "/path.csv", "//host/path.csv", "raw space.csv", "bad%2.csv", "bad#fragment",
    ] {
    assert_true(
      reconcile_issue_sarif(
        table,
        ["key"],
        table,
        ["key"],
        master_uri=invalid,
        detail_uri="ok.csv",
      )
      is Err(_),
    )
  }
}

///|
test "streamed SARIF matches the in-memory log and invalid keys emit no partial document" {
  let master = LookupTable::from_csv("master", "id\nA\nA\nB").unwrap()
  let detail = LookupTable::from_csv("detail", "ref\nA\nB\nC").unwrap()
  for
    (left, right, right_key) in [
      (master, detail, "ref"),
      (detail, detail, "ref"),
    ] {
    let left_key = if left.columns() == ["id"] { "id" } else { "ref" }
    let (expected, verdict) = reconcile_issue_sarif(
      left,
      [left_key],
      right,
      [right_key],
      master_uri="data/master.csv",
      detail_uri="data/detail.csv",
    ).unwrap()
    let chunks = []
    let actual = write_reconcile_issue_sarif(
      left,
      [left_key],
      right,
      [right_key],
      chunk => chunks.push(chunk),
      master_uri="data/master.csv",
      detail_uri="data/detail.csv",
    ).unwrap()
    assert_eq(actual, verdict)
    assert_eq(@json.parse(chunks.join("")), expected)
  }
  let chunks = []
  let failed = write_reconcile_issue_sarif(
    master,
    ["id"],
    detail,
    ["unknown"],
    chunk => chunks.push(chunk),
    master_uri="master.csv",
    detail_uri="detail.csv",
  )
  assert_true(failed is Err(_))
  assert_true(chunks.is_empty())
}

///|
test "lookup decodes colliding short cells and dense quoting without aliasing rows" {
  let many = "\"".repeat(256)
  let rows = [
    ["A1Z", "A2Z", "A3Z", ""],
    ["A2Z", "A3Z", "A1Z", many],
    ["A3Z", "A1Z", "A2Z", "𐀀,\r\n中\"🛫\""],
    ["A1Z", "A1Z", "A1Z", "e\u0301"],
    ["A4Z", "A1Z", "A1Z", "é"],
    ["A5Z", "A2Z", "A3Z", ""],
  ]
  let body = rows.map(encode_csv_record).join("")
  let text = "\uFEFFid,b,c,\"a\"\"d\"\r\n" + body[:body.length() - 2].to_owned()
  let parsed = LookupTable::from_csv("serials", text).unwrap()
  assert_eq(parsed.columns(), ["id", "b", "c", "a\"d"])
  assert_eq(parsed.table.rows.materialize(), rows)
  assert_eq(parsed.spans, [
    (1, 1),
    (2, 2),
    (3, 3),
    (4, 5),
    (6, 6),
    (7, 7),
    (8, 8),
  ])
}

///|
test "lookup values agree with the general decoder across record and cache boundaries" {
  for eol in ["\r", "\n", "\r\n"] {
    let text = [
      "key,v", "001,\"a\"\",b\"", "002,\"a\rb\nc\r\nd\"", "003,\"\"", "004,", "005,\"末\"",
    ].join(eol)
    for
      source in [
        text,
        text + eol,
        "key,v" + eol + ("A0Z,A1Z" + eol).repeat(2200) + "A2Z,A3Z",
      ] {
      let expected = input_from_csv("full", source).unwrap()
      let actual = LookupTable::from_csv("lookup", source).unwrap()
      assert_eq(actual.columns(), expected.header)
      assert_eq(actual.table.rows.materialize(), expected.rows)
    }
  }
  let one = LookupTable::from_csv("one", "id\r\n\r\n\"\"").unwrap()
  assert_eq(one.table.rows.materialize(), [[""], [""]])
  assert_eq(one.spans, [(1, 1), (2, 2), (3, 3)])
}

///|
test "lookup defers width errors until quote framing succeeds" {
  let text = "id,v\r\n1,\"two\nlines\"\r2\r\n3,"
  assert_true(
    LookupTable::from_csv("x", text + "\"bad")
    is Err("x: Unterminated quoted field"),
  )
  assert_true(
    LookupTable::from_csv("x", text + "b\"ad")
    is Err("x: Quote inside an unquoted field"),
  )
  assert_true(
    LookupTable::from_csv("x", text + "\"b\"ad")
    is Err("x: Unexpected character after closing quote"),
  )
  assert_true(
    LookupTable::from_csv("x", text + "good")
    is Err("x: CSV line 4 has an unexpected number of columns"),
  )
}
