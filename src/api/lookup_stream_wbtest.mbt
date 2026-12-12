///|
test "projected lookup agrees with batch across arbitrary chunk boundaries" {
  let m = "label,key,zone\r\n\"line\r\nnext\",\"x\"\"y\",南\r\nB,\" x\"\"y\",南\rc,002,东\nd,1,西"
  let keys = "[\"zone\",\"key\"]"
  let refs = "[\"region\",\"ref\"]"
  let cases = [
    "ref,note,region\r\n\"x\"\"y\",\"😀\r\n\"\",\",南\r\n002,foo,东\r1,ok,西",
    "ref,note,region\r\n,one,北\rZZ,test,南\r\n,xxx,", "ref,note,region\nx,y\n\"o\n\"oops",
    "ref,note,region\nA,\"unterminated", "ref,note,region\nQ,\"z\"\nX,bad\"quote,c",
  ]
  for d in cases {
    let expected = reconcile_csv_options(
      open_lookup_csv("m", m),
      open_lookup_csv("d", d),
      keys,
      refs,
      5,
      true,
      false,
    )
    for cut in 0..<=(m.length() + d.length()) {
      let master = open_reconcile_master("m", keys, 5, true)
      let left = if cut < m.length() { cut } else { m.length() }
      let right = cut - left
      guard m.get_view(end=left) is Some(a) && d.get_view(end=right) is Some(b) else {
        continue
      }
      assert_true(push_csv_chunk(master, a.to_owned()))
      assert_true(push_csv_chunk(master, m.exact_view(start=left).to_owned()))
      ignore(finish_csv_stream(master))
      let detail = open_reconcile_detail(master, "d", refs)
      if push_csv_chunk(detail, b.to_owned()) {
        ignore(push_csv_chunk(detail, d.exact_view(start=right).to_owned()))
      }
      assert_eq(finish_csv_stream(detail), expected)
    }
  }
}

///|
test "only a complete, previously unused master can be handed off" {
  let master = open_reconcile_master("m", "[\"id\"]", 5, false)
  let keys = "[\"ref\"]"
  assert_false(push_csv_chunk(open_reconcile_detail(master, "d", keys), "ref"))
  assert_true(push_csv_chunk(master, "id\n001\n"))
  ignore(finish_csv_stream(master))
  assert_false(push_csv_chunk(open_reconcile_detail(master, "d", "[]"), "ref"))
  let detail = open_reconcile_detail(master, "d", keys)
  assert_false(push_csv_chunk(open_reconcile_detail(master, "d", keys), "ref"))
  assert_true(push_csv_chunk(detail, "ref\n001"))
  let report = finish_csv_stream(detail)
  assert_true(report.contains("\"matched\":1"))
  assert_eq(finish_csv_stream(detail), report)
  assert_false(push_csv_chunk(detail, "\n002"))
  assert_true(finish_csv_stream(detail).contains("\"complete\":false"))
}

///|
test "too many separators retain one excess cell and preserve later syntax errors" {
  let master = open_reconcile_master("m", "[\"id\"]", 0, false)
  assert_true(push_csv_chunk(master, "id\nA,"))
  for _ in 0..<4096 {
    assert_true(push_csv_chunk(master, ",,,,,,,,"))
  }
  assert_eq(master.record.length(), 2)
  assert_true(push_csv_chunk(master, "\n\"unterminated"))
  let result = finish_csv_stream(master)
  assert_eq(
    result,
    reconcile_csv_options(
      open_lookup_csv("m", "id\nA,,\n\"unterminated"),
      open_lookup_csv("d", "ref\nA"),
      "[\"id\"]",
      "[\"ref\"]",
      0,
      false,
      false,
    ),
  )
}
