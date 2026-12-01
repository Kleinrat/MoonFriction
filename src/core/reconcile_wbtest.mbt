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
