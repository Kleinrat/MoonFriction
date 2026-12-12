///|
test "CSV dependency trace distinguishes direct breaks and current downstream links" {
  let before = LookupTable::from_csv(
    "old.csv", "id,parent,text\n1,,\"old\nname\"\n2,1,x\n3,2,y\n4,2,z",
  ).unwrap()
  let after = LookupTable::from_csv(
    "new.csv", "id,parent,text\n2,1,x\n3,2,y\n4,3,z",
  ).unwrap()
  let report = trace_csv_dependencies(
    [{ name: "chain", before, after, keys: ["id"], }],
    [{ parent: "chain", child: "chain", references: ["parent"], }],
  ).unwrap()
  assert_false(report.is_clean())
  assert_eq(report.roots.length(), 1)
  let root = report.roots[0]
  assert_eq(root.root.key, ["1"])
  assert_eq(root.root.old_lines, Some((2, 3)))
  assert_eq(root.affected.map(a => (a.target.key, a.kind, a.hops)), [
    (["2"], "direct_broken", 1),
    (["3"], "potential_downstream", 2),
    (["4"], "potential_downstream", 3),
  ])
  assert_eq(root.affected[2].path.map(s => s.record.key), [
    ["1"],
    ["2"],
    ["3"],
    ["4"],
  ])
  assert_eq(report.tables[0].direct_affected_rows, 1)
  assert_eq(report.tables[0].potential_affected_rows, 2)
}
