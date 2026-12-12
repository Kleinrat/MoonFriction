///|
fn evidence_fixture(
  left : String,
  right : String,
  approvals~ : Array[CsvEvidenceApproval] = [],
  related? : CsvDependents,
) -> CsvEvidenceReport {
  analyze_csv_evidence(
    LookupTable::from_csv("prior", "sku,id\n" + left).unwrap(),
    LookupTable::from_csv("current", "sku,id\n" + right).unwrap(),
    ["sku"],
    ["id"],
    approvals,
    related?,
  ).unwrap()
}

///|
fn evidence_ticket() -> CsvEvidenceApproval {
  {
    kind: "rekey",
    before: ["A"],
    after: ["B"],
    identity: ["01"],
    ticket: "R-25",
  }
}

///|
test "an independent identity match does not establish approval" {
  let left = "A,01\nX,02"
  let right = "Y,03\nB,01"
  let unverified = evidence_fixture(left, right)
  assert_eq((unverified.missing, unverified.added), (2, 2))
  assert_eq(unverified.cases.map(c => c.kind), ["rekey", "missing", "added"])
  assert_true(unverified.cases.all(c => c.status == "unexplained"))
  assert_eq(unverified.cases[0].reason, "identity_match_without_approval")
  assert_false(unverified.is_clean())
  let verified = evidence_fixture(left, right, approvals=[
    evidence_ticket(),
    { kind: "retire", before: ["X"], after: [], identity: ["02"], ticket: "T", },
    { kind: "add", before: [], after: ["Y"], identity: ["03"], ticket: "N", },
  ])
  assert_true(verified.is_clean())
  assert_true(verified.approval_checks.all(c => c.result == "matched"))
  assert_eq(verified.cases[0].ticket, Some("R-25"))
}

///|
test "competing tickets and contradictory identities cannot authorize a pairing" {
  let t = evidence_ticket()
  let duplicate = evidence_fixture("A,01", "B,01", approvals=[t, t])
  assert_eq(duplicate.cases[0].reason, "competing_approvals")
  assert_true(
    duplicate.approval_checks.all(a => a.result == "competing_approvals"),
  )
  let mismatch = evidence_fixture("A,01", "B,1", approvals=[t])
  assert_eq(mismatch.cases.map(c => c.kind), ["missing", "added"])
  assert_true(mismatch.cases.all(c => c.status == "conflict"))
  assert_eq(mismatch.approval_checks[0].result, "contradicted")
  let stale = evidence_fixture("C,9", "C,9", approvals=[t])
  assert_false(stale.is_clean())
  assert_eq(stale.approval_checks[0].result, "unobserved")
  let wrong = evidence_fixture("A,01", "B,01", approvals=[
    { ..t, identity: ["XX"], },
  ])
  assert_eq(wrong.cases[0].reason, "identity_mismatch")
}

///|
test "retained rows and invalid business keys participate in the uniqueness check" {
  let t = evidence_ticket()
  let duplicate = evidence_fixture("A,01\nX,01", "B,01\nX,01", approvals=[t])
  assert_eq(duplicate.identity_conflicts[0].old_lines, [(2, 2), (3, 3)])
  assert_true(duplicate.cases.all(c => c.status == "ambiguous"))
  assert_eq(duplicate.approval_checks[0].result, "ambiguous_identity")
  let reuse = evidence_fixture("A,01\nX,02", "X,01")
  assert_eq(reuse.cases.map(c => c.reason), [
    "identity_on_other_key", "retained_key_changed_identity",
  ])
  let hidden = evidence_fixture("A,01", "B,01\nB,02", approvals=[t])
  assert_eq(hidden.added, 0)
  assert_eq(hidden.key_conflicts[0].new_lines, [(2, 2), (3, 3)])
  assert_eq(hidden.approval_checks[0].result, "ambiguous_key")
  assert_false(hidden.is_clean())
  let blank = evidence_fixture("A,01", "B,", approvals=[
    { ..t, kind: "retire", after: [], },
  ])
  assert_true(blank.cases.all(c => c.status == "ambiguous"))
  assert_eq(blank.cases[0].reason, "incomplete_identity_coverage")
  assert_eq(blank.approval_checks[0].result, "ambiguous_identity")
}

///|
test "orders still need review after a valid authorization" {
  let orders = LookupTable::from_csv(
    "orders", "id,fk\n1,A\n2,A\n3,A\n4,A\n5,A\n6,A\n7,A\n7,A",
  ).unwrap()
  let related : CsvDependents = {
    before: orders,
    after: LookupTable::from_csv(
      "orders2", "id,fk\n1,A\n2,B\n3,C\n4,\n5,X\n7,A\n8,A",
    ).unwrap(),
    keys: ["id"],
    references: ["fk"],
  }
  let report = evidence_fixture(
    "A,01\nC,02",
    "B,01\nC,02",
    approvals=[evidence_ticket()],
    related~,
  )
  let c = report.cases[0]
  assert_eq(c.status, "authorized")
  assert_eq(c.priority, 1)
  assert_eq(c.affected_keys, [["1"]])
  assert_eq(c.order_checks.map(link => link.result), [
    "target_removed", "same_identity", "other_target", "empty_reference", "unresolved_reference",
    "order_missing",
  ])
  assert_eq(report.impact.unwrap().child_conflicts[0].key, ["7"])
  assert_false(report.is_clean())
}

///|
test "a valid foreign key can still point to a different product" {
  let before = LookupTable::from_csv("old", "id,fk\nO,A").unwrap()
  let related : CsvDependents = {
    before,
    after: LookupTable::from_csv("new", "id,fk\nO,C").unwrap(),
    keys: ["id"],
    references: ["fk"],
  }
  let r = evidence_fixture(
    "A,01\nC,02",
    "B,01\nC,02",
    approvals=[evidence_ticket()],
    related~,
  )
  assert_true(r.impact.unwrap().is_clean())
  assert_false(r.is_clean())
  assert_eq(r.cases[0].priority, 2)
  assert_eq(r.cases[0].order_checks[0].result, "other_target")
  let fixed = evidence_fixture("A,01", "B,01", approvals=[evidence_ticket()], related={
    ..related,
    after: LookupTable::from_csv("fixed", "id,fk\nO,B").unwrap(),
  })
  assert_true(fixed.is_clean())
}

///|
test "no permanent identity, dependent columns and malformed approvals fail closed" {
  let a = LookupTable::from_csv("prior", "sku,id\nA,01").unwrap()
  let b = LookupTable::from_csv("current", "sku,id\nB,01").unwrap()
  let weak = analyze_csv_evidence(a, b, ["sku"], [], []).unwrap()
  assert_eq(weak.cases.length(), 2)
  assert_true(weak.cases.all(c => c.reason == "no_independent_identity"))
  assert_true(
    analyze_csv_evidence(a, b, ["sku"], [], [evidence_ticket()]) is Err(_),
  )
  assert_true(analyze_csv_evidence(a, b, ["sku"], ["sku", "id"], []) is Err(_))
  assert_true(analyze_csv_evidence(a, b, ["sku"], ["sku"], []) is Err(_))
  let t = evidence_ticket()
  for
    invalid in [
      { ..t, ticket: " ", },
      { ..t, before: [], },
      { ..t, kind: "rename", },
      { ..t, after: ["A"], },
    ] {
    assert_true(
      analyze_csv_evidence(a, b, ["sku"], ["id"], [invalid]) is Err(_),
    )
  }
}

///|
test "competing endpoints and blank order keys do not yield a clean review" {
  let t = evidence_ticket()
  let overlap = evidence_fixture("A,01\nC,02", "B,01", approvals=[
    t,
    { ..t, before: ["C"], identity: ["02"], ticket: "other", },
  ])
  assert_true(
    overlap.approval_checks.all(a => a.result == "competing_approvals"),
  )
  assert_true(overlap.cases.all(c => c.status == "conflict"))
  let a = LookupTable::from_csv("prior", "sku,id\nA,01").unwrap()
  let b = LookupTable::from_csv("current", "sku,id\nB,01").unwrap()
  let orders = LookupTable::from_csv("orders", "id,fk\n ,A").unwrap()
  assert_true(
    analyze_csv_evidence(a, b, ["sku"], ["id"], [t], related={
      before: orders,
      after: orders,
      keys: ["id"],
      references: ["fk"],
    })
    is Err(_),
  )
}
