///|
fn audit_fixture(name : String, text : String) -> LookupTable {
  guard LookupTable::from_csv(name, text) is Ok(table) else {
    abort("Invalid fixture")
  }
  table
}

///|
test "exact composite keys retain duplicate, missing and unknown evidence" {
  let m = audit_fixture(
    "book", "k,p,l,r,n,m\n001,x,A,B,01,1\n1,x,A,B,1,0\n1,x,A,B,1,0\n2,x,A,B,?,0\n3,x,A,B,0,0\n4,x,A,B,1,1\n5,x,A,B,1,1\n6,x,A,A,1,1\n7,x,A,B,2147483648,0\n,x,A,B,0,0",
  )
  let c = audit_fixture(
    "detail", "a,b,side,memo\n001,x,A,\"note\n2\"\n001,x,B,n\n1,x,A,n\n2,x,A,n\n3,x,A,n\n4,x,A,n\n5,x,C,n\n6,x,A,n\n7,x,A,n\n8,x,A,n\n,x,A,n",
  )
  let rule : EventAuditRule = {
    keys: ["k", "p"],
    references: ["a", "b"],
    parties: ["l", "r"],
    actor: "side",
    totals: ["n", "m"],
  }
  guard audit_event_totals(m, c, rule) is Ok(report) else {
    fail("Expected complete audit")
  }
  assert_false(report.is_clean())
  assert_eq(report.unkeyed_events, 1)
  assert_eq(report.unkeyed_masters, 1)
  assert_eq(report.ambiguous_keys, 1)
  let groups = report.groups
  assert_eq(groups.map(g => g.status), [
    "matched", "ambiguous", "unknown_totals", "excess", "shortfall", "unknown_actor",
    "invalid_parties", "unknown_totals", "orphan",
  ])
  assert_eq(groups[0].first_event_lines, (2, 3))
  assert_eq(groups[5].first_unknown_lines, Some((9, 9)))
  assert_eq(groups[1].parents, 2)
  assert_eq(groups[1].observed, [])
  assert_eq(groups[7].declared, [])
  assert_eq(groups[8].parent_lines, None)
  assert_true(audit_event_totals(m, c, { ..rule, keys: [], }) is Err(_))
  assert_true(audit_event_totals(m, c, { ..rule, totals: ["m"], }) is Err(_))
  assert_true(
    audit_event_totals(m, c, { ..rule, parties: ["l", "l"], }) is Err(_),
  )
}

///|
test "audit actors without imposing counts or treating absent details as zero" {
  let p = audit_fixture("P", "key,left,right\n0,红,蓝\n1,红,黄")
  let c = audit_fixture("C", "id,who\n1,黄")
  let rule : EventAuditRule = {
    keys: ["key"],
    references: ["id"],
    parties: ["left", "right"],
    actor: "who",
    totals: [],
  }
  guard audit_event_totals(p, c, rule) is Ok(r) else {
    fail("Expected a clean audit")
  }
  assert_true(r.is_clean())
  assert_eq(r.groups.length(), 1)
  assert_eq(r.groups[0].observed, [0, 1])
  assert_eq(r.groups[0].declared, [])
  assert_true(audit_event_totals(p, c, { ..rule, actor: "missing", }) is Err(_))
}
