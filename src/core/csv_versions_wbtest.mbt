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
