///|
test "a replacement escapes the count threshold but not an identity check" {
  let before = LookupTable::from_csv(
    "prior", "id,shop,note\r\n001,N,\"two\r\nlines\"\r\n1,N,x",
  ).unwrap()
  let after = LookupTable::from_csv("now", "shop,id\nN,1\nN,2").unwrap()
  let report = diagnose_csv_versions(
    before,
    after,
    ["id"],
    ["shop"],
    min_loss=99,
  ).unwrap()
  assert_true(report.counts.is_clean())
  assert_false(report.is_clean())
  assert_eq(report.impact, None)
  assert_eq(report.missing, [
    {
      key: ["001"],
      group: ["N"],
      old_lines: (2, 3),
      reason: "count_offset",
      affected_keys: [],
    },
  ])
  assert_eq(report.added, [{ key: ["2"], group: ["N"], new_lines: (3, 3), }])
  assert_eq(report.balances.length(), 1)
  let b = report.balances[0]
  assert_eq((b.old_count, b.new_count, b.missing, b.added), (2, 2, 1, 1))
}

///|
test "a group can disappear because its record moved with its links intact" {
  let a = LookupTable::from_csv("a", "id,region,shop\n0001,北,甲").unwrap()
  let b = LookupTable::from_csv("b", "shop,id,region\n乙,0001,南").unwrap()
  let c = LookupTable::from_csv("child", "order,fk\nx,0001").unwrap()
  let related : CsvDependents = {
    before: c,
    after: c,
    keys: ["order"],
    references: ["fk"],
  }
  let r = diagnose_csv_versions(a, b, ["id"], ["region", "shop"], related~).unwrap()
  assert_true(
    r.missing.is_empty() &&
    r.added.is_empty() &&
    r.impact.unwrap().findings.is_empty(),
  )
  assert_eq(r.counts.alert_count, 1)
  assert_false(r.is_clean())
  assert_eq(r.moved, [
    {
      key: ["0001"],
      old_group: ["北", "甲"],
      new_group: ["南", "乙"],
      old_lines: (2, 2),
      new_lines: (2, 2),
    },
  ])
  assert_eq(r.balances.map(b => (b.moved_in, b.moved_out)), [(0, 1), (1, 0)])
  assert_true(
    diagnose_csv_versions(a, b, ["id"], ["shop"], min_loss=2)
    .unwrap()
    .is_clean(),
  )
}

///|
test "a child must retain the same uniquely resolved reference to be attributed" {
  let a = LookupTable::from_csv("a", "id,group\nx,z\ny,z").unwrap()
  let b = LookupTable::from_csv("b", "id,group\ny,z").unwrap()
  let c = LookupTable::from_csv("child", "id,ref\nE,x\nA,x\nB,y\nC,q\nF,x\nF,x").unwrap()
  let d = LookupTable::from_csv(
    "current", "ref,id\nx,B\nx,E\nx,D\nx,A\nq,C\nx,F",
  ).unwrap()
  let r = diagnose_csv_versions(a, b, ["id"], ["group"], related={
    before: c,
    after: d,
    keys: ["id"],
    references: ["ref"],
  }).unwrap()
  assert_eq(r.missing.length(), 1)
  assert_eq(r.missing[0].affected_keys, [["A"], ["E"]])
  let impact = r.impact.unwrap()
  assert_eq(
    impact,
    compare_reference_impact(a, b, c, d, ["id"], ["id"], ["ref"]).unwrap(),
  )
  assert_eq(impact.child_conflicts[0].key, ["F"])
  assert_eq(impact.findings.map(f => f.reason), [
    "target_removed", "reference_changed", "already_missing", "source_added", "target_removed",
  ])
}

///|
test "balances include both sides of ambiguous keys without inventing a removal" {
  let a = LookupTable::from_csv("a", "id,g\nx,A\nx,B\n,A").unwrap()
  let b = LookupTable::from_csv("b", "id,g\nx,B\n,C").unwrap()
  let r = diagnose_csv_versions(a, b, ["id"], ["g"]).unwrap()
  assert_false(r.is_clean())
  assert_true(r.missing.is_empty() && r.added.is_empty() && r.moved.is_empty())
  assert_eq(r.conflicts.length(), 2)
  assert_eq(r.balances.map(b => (b.group[0], b.conflict_old, b.conflict_new)), [
    ("A", 2, 0),
    ("B", 1, 1),
    ("C", 0, 1),
  ])
}

///|
test "diagnosis refuses malformed grouping and invalid relationship configurations" {
  let a = LookupTable::from_csv("old", "id,g\nA,ok").unwrap()
  let b = LookupTable::from_csv("missing-group", "id,g\nA,").unwrap()
  assert_true(
    diagnose_csv_versions(a, b, ["id"], ["g"]) is Err(e) &&
    e.contains("missing-group") &&
    e.contains("CSV line 2"),
  )
  assert_true(diagnose_csv_versions(a, a, ["id", "id"], ["g"]) is Err(_))
  assert_true(diagnose_csv_versions(a, a, ["id"], ["g", "g"]) is Err(_))
  assert_true(
    diagnose_csv_versions(a, a, ["id"], ["g"], related={
      before: a,
      after: a,
      keys: ["id"],
      references: [],
    })
    is Err(_),
  )
  assert_true(
    diagnose_csv_versions(a, a, ["id"], ["g"], related={
      before: a,
      after: a,
      keys: [],
      references: ["g"],
    })
    is Err(_),
  )
  assert_true(
    diagnose_csv_versions(a, a, ["id"], ["g"], min_percent=101) is Err(_),
  )
}
