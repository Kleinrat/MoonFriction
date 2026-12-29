///|
test "data diff is invariant to row and column order and retains textual tuple boundaries" {
  let a = LookupTable::from_csv(
    "old", "wh,id,title\nAA,001,first\nAA,1,second\n\"A,A\",1,third\nA,\"A,1\",fourth",
  ).unwrap()
  let b = LookupTable::from_csv(
    "new", "title,id,wh\nfourth,\"A,1\",A\nthird,1,\"A,A\"\nsecond,1,AA\nfirst,001,AA",
  ).unwrap()
  let r = compare_csv_versions(a, b, ["wh", "id"]).unwrap()
  assert_eq(r.unchanged, 4)
  assert_true(
    r.added.is_empty() &&
    r.removed.is_empty() &&
    r.changed.is_empty() &&
    r.conflicts.is_empty() &&
    r.is_clean(),
  )
}

///|
test "data diff returns field values and both complete CSV spans" {
  let a = LookupTable::from_csv(
    "old", "id,name,old_only,zone\n100,\"Old\nname\",x,\n001,same,x,A\n1,gone,x,Q",
  ).unwrap()
  let b = LookupTable::from_csv(
    "new", "zone,id,name,new_only\nA,001,same,y\nB,10,added,y\nLocalBus,100,\"New\n\nname\",y",
  ).unwrap()
  let r = compare_csv_versions(a, b, ["id"]).unwrap()
  assert_eq(r.columns_removed, ["old_only"])
  assert_eq(r.columns_added, ["new_only"])
  assert_eq(r.unchanged, 1)
  assert_eq(
    (r.added[0].key, r.added[0].lines, r.added[0].values["name"]),
    (["10"], (3, 3), "added"),
  )
  assert_eq(
    (r.removed[0].key, r.removed[0].lines, r.removed[0].values["name"]),
    (["1"], (5, 5), "gone"),
  )
  assert_eq(r.changed.length(), 1)
  let c = r.changed[0]
  assert_eq((c.key, c.old_lines, c.new_lines), (["100"], (2, 3), (4, 6)))
  assert_eq(c.fields, [
    { field: "name", before: "Old\nname", after: "New\n\nname", },
    { field: "zone", before: "", after: "LocalBus", },
  ])
}

///|
test "incomplete and non-unique keys retain all conflicting spans and never pair" {
  let a = LookupTable::from_csv(
    "old", "id,v\nA,1\nA,\"two\nlines\"\nA,3\n,4\nB,ok",
  ).unwrap()
  let b = LookupTable::from_csv("new", "id,v\n,5\nA,sole\nB,ok\nC,1\nC,2").unwrap()
  let r = compare_csv_versions(a, b, ["id"]).unwrap()
  assert_eq((r.old_rows, r.new_rows, r.unchanged), (5, 5, 1))
  assert_true(
    !r.is_clean() &&
    r.changed.is_empty() &&
    r.added.is_empty() &&
    r.removed.is_empty(),
  )
  assert_eq(r.conflicts, [
    {
      key: [""],
      reason: "empty_key",
      old_lines: [(6, 6)],
      new_lines: [(2, 2)],
    },
    {
      key: ["A"],
      reason: "duplicate_key",
      old_lines: [(2, 2), (3, 4), (5, 5)],
      new_lines: [(3, 3)],
    },
    {
      key: ["C"],
      reason: "duplicate_key",
      old_lines: [],
      new_lines: [(5, 5), (6, 6)],
    },
  ])
}

///|
test "data diff rejects invalid keys and represents header-only changes" {
  let old = LookupTable::from_csv("old", "id,c1").unwrap()
  let now = LookupTable::from_csv("new", "id,c2").unwrap()
  for key in [[], ["c1"], ["id", "id"]] {
    assert_true(compare_csv_versions(old, now, key) is Err(_))
  }
  let r = compare_csv_versions(old, now, ["id"]).unwrap()
  assert_eq((r.old_rows, r.new_rows, r.unchanged), (0, 0, 0))
  assert_eq((r.columns_added, r.columns_removed), (["c2"], ["c1"]))
  assert_true(
    compare_reference_impact(old, now, old, now, ["id"], ["id"], []) is Err(_),
  )
  assert_true(
    compare_reference_impact(old, now, old, now, ["id"], ["id"], ["c1"])
    is Err(_),
  )
}

///|
test "reference impacts distinguish cause, persistent failure and recovery" {
  let p1 = LookupTable::from_csv("products1", "id\n001\n1").unwrap()
  let p2 = LookupTable::from_csv("products2", "id\n1\n2").unwrap()
  let c1 = LookupTable::from_csv(
    "orders1", "doc,item\na,001\nb,1\nc,not-found\nd,2\nh,not-found\ni,1\nj,same-missing",
  ).unwrap()
  let c2 = LookupTable::from_csv(
    "orders2", "item,doc\n001,a\nnew-id,b\nstill-absent,c\n2,d\n001,e\n,f\n1,i\nsame-missing,j",
  ).unwrap()
  let r = compare_reference_impact(p1, p2, c1, c2, ["id"], ["doc"], ["item"]).unwrap()
  assert_true(!r.is_clean())
  assert_eq(
    r.findings.map(f => (f.key[0], f.reason, f.old_status, f.new_status)),
    [
      ("a", "target_removed", "matched", "missing"),
      ("b", "reference_changed", "matched", "missing"),
      ("c", "reference_changed", "missing", "missing"),
      ("d", "restored", "missing", "matched"),
      ("e", "source_added", "absent", "missing"),
      ("f", "empty_reference", "absent", "empty"),
      ("h", "source_removed", "missing", "absent"),
      ("j", "already_missing", "missing", "missing"),
    ],
  )
  let first = r.findings[0]
  assert_eq(first.old_reference, Some(["001"]))
  assert_eq(first.new_reference, Some(["001"]))
  assert_eq(
    (first.old_child_lines, first.new_child_lines),
    (Some((2, 2)), Some((2, 2))),
  )
  assert_eq((first.old_parent_lines, first.new_parent_lines), ([(2, 2)], []))
  assert_eq(r.findings[4].old_child_lines, None)
}

///|
test "no attribution through an ambiguous source or target identity in either version" {
  let p1 = LookupTable::from_csv("products1", "id\nA\nA\nB").unwrap()
  let p2 = LookupTable::from_csv("products2", "id\nB\nB").unwrap()
  let c1 = LookupTable::from_csv("orders1", "doc,item\n1,A\n2,B\n2,A\n,foo").unwrap()
  let c2 = LookupTable::from_csv("orders2", "doc,item\n1,A\n2,B\n3,A\n4,B").unwrap()
  let r = compare_reference_impact(p1, p2, c1, c2, ["id"], ["doc"], ["item"]).unwrap()
  assert_true(!r.is_clean())
  assert_eq(r.parent_conflicts.length(), 2)
  assert_eq(r.parent_conflicts[0].old_lines, [(2, 2), (3, 3)])
  assert_eq(r.child_conflicts.length(), 2)
  assert_eq(r.child_conflicts[1].new_lines, [(3, 3)])
  assert_eq(r.findings.map(f => (f.key[0], f.reason)), [
    ("1", "ambiguous_target"),
    ("3", "ambiguous_target"),
    ("4", "ambiguous_target"),
  ])
}

///|
test "composite foreign keys are textual and any blank component carries no reference" {
  let p1 = LookupTable::from_csv("old", "region,id\nwest,001\nwest,1").unwrap()
  let p2 = LookupTable::from_csv("new", "id,region\n1,west").unwrap()
  let c1 = LookupTable::from_csv(
    "child", "doc,area,prod\no,west,001\np,west,1\nq,,1",
  ).unwrap()
  let r = compare_reference_impact(p1, p2, c1, c1, ["region", "id"], ["doc"], [
    "area", "prod",
  ]).unwrap()
  assert_eq(r.findings.map(f => (f.key, f.reason)), [
    (["o"], "target_removed"),
    (["q"], "empty_reference"),
  ])
  assert_eq(r.findings[0].old_reference, Some(["west", "001"]))
  let clean = compare_reference_impact(
    p1,
    p1,
    c1,
    c1,
    ["region", "id"],
    ["doc"],
    ["area", "prod"],
  ).unwrap()
  assert_true(clean.is_clean())
}

///|
test "late duplicates on either side preserve every span and empty-key priority" {
  let a = LookupTable::from_csv(
    "old", "id,v\nz,ok\n,a\nA,\"a\nb\"\n,b\nA,y\nB,b\nA,z",
  ).unwrap()
  let b = LookupTable::from_csv(
    "new", "v,id\na,A\nok,z\nb,B\nq,A\nc,\nd,B\n\"e\nf\",A",
  ).unwrap()
  let diff = compare_csv_versions(a, b, ["id"]).unwrap()
  assert_eq(diff.unchanged, 1)
  assert_eq((diff.added, diff.removed, diff.changed), ([], [], []))
  assert_eq(diff.conflicts, [
    {
      key: [""],
      reason: "empty_key",
      old_lines: [(3, 3), (6, 6)],
      new_lines: [(6, 6)],
    },
    {
      key: ["A"],
      reason: "duplicate_key",
      old_lines: [(4, 5), (7, 7), (9, 9)],
      new_lines: [(2, 2), (5, 5), (8, 9)],
    },
    {
      key: ["B"],
      reason: "duplicate_key",
      old_lines: [(8, 8)],
      new_lines: [(4, 4), (7, 7)],
    },
  ])
}

///|
test "output groups use tuple order despite interleaved rows and permuted columns" {
  let a = LookupTable::from_csv(
    "old", "site,id,v\n杭,9,x\n杭,10,b\n杭,2,c\n杭,02,y\nA,a,x\nA,a,x\nA,,v",
  ).unwrap()
  let b = LookupTable::from_csv(
    "new", "v,id,site\nx,1,杭\ny,2,杭\nx,001,杭\nz,10,杭\nx,a,A\nx,a,A",
  ).unwrap()
  let diff = compare_csv_versions(a, b, ["site", "id"]).unwrap()
  assert_eq(diff.added.map(r => r.key), [["杭", "001"], ["杭", "1"]])
  assert_eq(diff.removed.map(r => r.key), [["杭", "02"], ["杭", "9"]])
  assert_eq(diff.changed.map(r => r.key), [["杭", "10"], ["杭", "2"]])
  assert_eq(diff.conflicts.map(r => r.key), [["A", ""], ["A", "a"]])
  assert_eq(diff.conflicts[1].new_lines, [(6, 6), (7, 7)])
}

///|
test "streamed records and owned cells agree through repeated mixed comparisons" {
  let a = LookupTable::from_csv(
    "a", "\uFEFFid,left,right\r1,\"甲\r\n乙\",b\r2,\"\",🚀\r",
  ).unwrap()
  let b = LookupTable::from_csv(
    "b", "id,right,left\r\n1,\"甲\r\n乙\",b\r\n2,🚀,",
  ).unwrap()
  let diff = compare_csv_versions(a, b, ["id"]).unwrap()
  assert_eq(diff.unchanged, 1)
  assert_eq(diff.changed[0].old_lines, (2, 3))
  assert_eq(diff.changed[0].fields, [
    { field: "left", before: "甲\r\n乙", after: "b", },
    { field: "right", before: "b", after: "甲\r\n乙", },
  ])
  assert_true(a.table.rows.data.is_empty() && b.table.rows.data.is_empty())
  assert_eq(compare_csv_versions(b, b, ["id"]).unwrap().unchanged, 2)
  ignore(a.table.rows.materialize())
  assert_eq(compare_csv_versions(a, b, ["id"]).unwrap(), diff)
  ignore(b.table.rows.materialize())
  assert_eq(compare_csv_versions(a, b, ["id"]).unwrap(), diff)
}

///|
test "a trailing duplicate overrides a change even with a quoted key across logical records" {
  let a = LookupTable::from_csv("a", "id,v\r\n\"x\ny\",old").unwrap()
  let b = LookupTable::from_csv(
    "b", "id,v\n\"x\ny\",new\nother,ok\n\"x\ny\",old",
  ).unwrap()
  let diff = compare_csv_versions(a, b, ["id"]).unwrap()
  assert_true(diff.changed.is_empty() && diff.removed.is_empty())
  assert_eq(diff.added[0].key, ["other"])
  assert_eq(diff.conflicts[0].new_lines, [(2, 3), (5, 6)])
  assert_eq(diff.conflicts[0].old_lines, [(2, 3)])
  assert_true(b.table.rows.data.is_empty())
}

///|
test "short shared cells preserve outliers between samples and mixed projections" {
  let text = StringBuilder()
  text.write_string("id,item,note\n")
  for i in 0..<1600 {
    let value = if i == 17 {
      "\"line\nwith\"\"quote\""
    } else {
      "shared-01234567890123456789"
    }
    text.write_string("\{i},shared-01234567890123456789,\{value}\n")
  }
  let a = LookupTable::from_csv("a", text.to_string()).unwrap()
  assert_true(a.table.rows.source is None)
  let b = LookupTable::from_csv("b", "id,note\n17,ok").unwrap()
  let diff = compare_csv_versions(a, b, ["id"]).unwrap()
  assert_eq(diff.removed.length(), 1599)
  assert_eq(diff.changed[0].fields[0].before, "line\nwith\"quote")
  assert_eq(diff.changed[0].old_lines, (19, 20))
  assert_true(b.table.rows.data.is_empty())
}
