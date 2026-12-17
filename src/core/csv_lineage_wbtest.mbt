///|
fn lineage_fixture(before : String, after : String) -> TraceTableInput {
  {
    name: "t",
    before: LookupTable::from_csv("old.csv", before).unwrap(),
    after: LookupTable::from_csv("new.csv", after).unwrap(),
    keys: ["id"],
  }
}

///|
test "lineage joins fields, preserves spans, distinguishes a new copy discrepancy from reachability" {
  let table = lineage_fixture(
    "id,parent,note,cost,total\n1,,\"a\nb\",10,0\n2,1,x,10,5\n3,2,y,10,9", "total,id,cost,parent,note\n9,3,10,2,y\n5,2,10,1,x\n0,1,12,,\"a\nb\"",
  )
  let report = trace_csv_lineage(
    [table],
    [{ parent: "t", child: "t", references: ["parent"], }],
    [
      { relationship_index: 0, source: "cost", target: "cost", mode: "copy", },
      {
        relationship_index: 0,
        source: "cost",
        target: "total",
        mode: "dependency",
      },
    ],
  ).unwrap()
  assert_false(report.is_clean())
  assert_eq(report.roots.length(), 2)
  let root = report.roots[0]
  let cell = report.cells[root.cell]
  assert_eq((cell.before, cell.after), (Some("10"), "12"))
  assert_eq(cell.record.old_lines, Some((2, 3)))
  assert_eq(cell.record.new_lines, Some((4, 5)))
  assert_eq(report.mappings[0].mismatches[0].kind, "introduced")
  assert_eq(report.roots[1].mismatch_mappings, [0])
  assert_false(report.roots[1].changed)
  assert_eq(
    root.affected.map(effect => {
      let child = report.cells[effect.target]
      (child.record.key[0], child.field, effect.hops, effect.kind)
    }),
    [
      ("2", "cost", 1, "direct_mismatch"),
      ("2", "total", 1, "potential_downstream"),
      ("3", "cost", 2, "potential_downstream"),
      ("3", "total", 2, "potential_downstream"),
    ],
  )
  assert_eq(root.affected[3].path.map(s => s.mapping_index), [
    None,
    Some(0),
    Some(1),
  ])
  assert_eq(report.tables[0].direct_affected_rows, 1)
  assert_eq(report.tables[0].potential_affected_rows, 2)
}

///|
test "lineage preserves current matches but refuses new attribution after reparenting and prior mismatch" {
  let table = lineage_fixture(
    "id,parent,v\n1,,a\n2,,z\n3,2,a\n4,1,y\n5,1,a", "id,parent,v\n1,,b\n2,,z\n3,1,a\n4,1,y\n5,1,b\n6,1,a",
  )
  let report = trace_csv_lineage(
    [table],
    [{ parent: "t", child: "t", references: ["parent"], }],
    [{ relationship_index: 0, source: "v", target: "v", mode: "copy", }],
  ).unwrap()
  let mapping = report.mappings[0]
  assert_eq((mapping.current_links, mapping.stable_links), (4, 2))
  assert_eq(mapping.mismatches.map(m => m.kind), [
    "unpaired", "preexisting", "unpaired",
  ])
  assert_eq(report.cells[mapping.mismatches[2].target].before, None)
  assert_eq(report.tables[0].direct_affected_rows, 0)
  assert_true(
    report.roots[0].affected.all(e => e.kind == "potential_downstream"),
  )
}

///|
test "lineage excludes both historical and current ambiguity and empty identities" {
  let table = lineage_fixture(
    "id,parent,v\n1,,a\n1,,a\n2,1,b\n3,,a\n4,3,c", "id,parent,v\n1,,b\n2,1,b\n3,,b\n3,,c\n4,3,c\n,1,q",
  )
  let report = trace_csv_lineage(
    [table],
    [{ parent: "t", child: "t", references: ["parent"], }],
    [{ relationship_index: 0, source: "v", target: "v", mode: "copy", }],
  ).unwrap()
  assert_false(report.is_clean())
  assert_eq(report.tables[0].conflicts.length(), 3)
  assert_eq(report.mappings[0].current_links, 0)
  // Four physical rows lack a unique identity and two more refer to conflicted parents.
  assert_eq(report.relationships[0].excluded_conflicted_links, 6)
  assert_true(report.roots.is_empty())
}

///|
test "lineage shortest path prioritizes a proven discrepancy over a parallel declaration, breaks cycles" {
  let table = lineage_fixture(
    "id,p,q,v\n1,4,,a\n2,1,1,a\n3,1,,a\n4,2,3,a", "id,p,q,v\n1,4,,b\n2,1,1,a\n3,1,,a\n4,2,3,a",
  )
  let report = trace_csv_lineage(
    [table],
    [
      { parent: "t", child: "t", references: ["p"], },
      { parent: "t", child: "t", references: ["q"], },
    ],
    [
      { relationship_index: 0, source: "v", target: "v", mode: "dependency", },
      { relationship_index: 1, source: "v", target: "v", mode: "copy", },
    ],
  ).unwrap()
  let effects = report.roots[0].affected
  assert_eq(effects.length(), 3)
  assert_eq(effects[0].kind, "direct_mismatch")
  assert_eq(effects[0].path[1].mapping_index, Some(1))
  assert_eq(effects[2].hops, 2)
  assert_eq(report.cells[effects[2].target].record.key, ["4"])
}

///|
test "lineage catches invalid mappings at the library boundary, accepts ordinary changes" {
  let table = lineage_fixture("id,p,v\n1,,a\n2,1,z", "id,p,v\n1,,b\n2,1,z")
  let relationships : Array[TraceRelationship] = [
    { parent: "t", child: "t", references: ["p"], },
  ]
  let m : LineageMapping = {
    relationship_index: 0,
    source: "v",
    target: "v",
    mode: "dependency",
  }
  let clean = trace_csv_lineage([table], relationships, [m]).unwrap()
  assert_true(clean.is_clean())
  assert_eq(clean.roots.length(), 1)
  assert_eq(clean.roots[0].affected.length(), 1)
  let invalid : Array[Array[LineageMapping]] = [
    [],
    [m, m],
    [m, { ..m, mode: "copy", }],
    [{ ..m, mode: "infer", }],
    [{ ..m, relationship_index: -1, }],
    [{ ..m, relationship_index: 1, }],
    [{ ..m, target: "unknown", }],
  ]
  for plan in invalid {
    assert_true(trace_csv_lineage([table], relationships, plan) is Err(_))
  }
}

///|
test "lineage charges repeated row findings even with no changed cells" {
  let table = lineage_fixture("id,p,q,v\nA,,,x", "id,p,q,v\nA,,,x")
  let relations : Array[TraceRelationship] = [
    { parent: "t", child: "t", references: ["p"], },
    { parent: "t", child: "t", references: ["q"], },
  ]
  let evidence : TraceEvidenceBudget = { remaining: 300, }
  assert_true(trace_graph([table], relations, evidence~) is Err(_))
  assert_true(evidence.remaining < 0)
  assert_true(trace_graph([table], relations) is Ok(_))
}
