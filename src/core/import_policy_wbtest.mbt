///|
test "grants bind exact paths without rounding descriptor literals" {
  let doc =
    #|{"resources":[{"name":"a","path":[".data/甲.csv",".data/乙.csv"],"schema":".data/s.json","n":9007199254740993}]}
  let grants = [".data/乙.csv", ".data/s.json", ".data/甲.csv"]
  let plan = bind_hidden_files(doc, grants).unwrap()
  assert_true(plan.descriptor.contains("9007199254740993"))
  assert_eq(plan.files["__mf_bound__/2/甲.csv"], ".data/甲.csv")
  assert_true(bind_hidden_files(doc, [".data/甲.csv"]) is Err(_))
  assert_true(bind_hidden_files(doc, grants + [".data/s.json"]) is Err(_))
  for
    p in ["../.d/a", ".d/../a", "https://x/.d/a", "/.d/a", ".d\\a", "data.csv"] {
    let s = Json::object({ "resources": Json::array([{ "path": p }]) })
    assert_true(bind_hidden_files(s.stringify(), [p]) is Err(_))
  }
}

///|
test "recovery across a CRLF split, a closing quote and a separate EOF" {
  let changes = []
  let rows = []
  let reader = CsvRecordReader::recovering((code, a, b, f) => {
    changes.push((code, a, b, f))
  })
  for part in ["a,b\r", "\n1,\"甲\"", "x\r\n2,\"乙\r", "\n丙", ""] {
    assert_true(
      reader
      .read(
        part,
        (row, _, _) => {
          rows.push(row)
          true
        },
        eof=part == "",
      )
      .unwrap(),
    )
  }
  assert_eq(rows, [["a", "b"], ["1", "甲x"], ["2", "乙\r\n丙"]])
  assert_eq(changes, [("trailing-text", 2, 2, 2), ("unclosed-quote", 3, 4, 2)])
}
