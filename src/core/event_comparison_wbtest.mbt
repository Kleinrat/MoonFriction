///|
fn compare_event_fixture(
  previous : String,
  past : String,
  current : String,
  now : String,
  coverage~ : Bool = false,
) -> EventComparison {
  let header = "id,left,right,a,b\n"
  let detail = "batch,l,r,side\n"
  compare_event_audits(
    audit_fixture("previous", header + previous),
    audit_fixture("old items", detail + past),
    audit_fixture("current", header + current),
    audit_fixture("new items", detail + now),
    {
      keys: ["id", "left", "right"],
      references: ["batch", "l", "r"],
      parties: ["left", "right"],
      actor: "side",
      totals: ["a", "b"],
    },
    require_coverage=coverage,
  ).unwrap()
}

///|
test "only a consistent exact key clears the previous discrepancy" {
  let m = "01,A,B,1,0"
  let c = "01,A,B,A"
  let two = c + "\n" + c
  let first = compare_event_fixture(m, c, m, two)
  assert_false(first.is_clean())
  let conflict = first.incidents[0]
  assert_eq((conflict.phase, conflict.action), ("new", "review_totals"))
  assert_eq(conflict.after.unwrap().observed, [2, 0])
  let again = compare_event_fixture(m, two, m, two)
  assert_eq(again.incidents[0].phase, "ongoing")
  let changed = compare_event_fixture(m, two, "01,A,B,3,0", two)
  assert_eq(changed.incidents[0].phase, "ongoing")
  assert_eq(changed.incidents[0].action, "review_coverage")
  let lost = compare_event_fixture(m, two, "1,A,B,2,0", "1,A,B,A\n1,A,B,A")
  assert_false(lost.is_clean())
  assert_eq(lost.incidents[0].phase, "unverifiable")
  assert_eq(lost.incidents[0].after, None)
  let clear = compare_event_fixture(m, two, "01,A,B,2,0", two)
  assert_true(clear.is_clean())
  assert_eq(clear.incidents[0].phase, "restored")
  assert_eq(clear.incidents[0].after.unwrap().declared, [2, 0])
}

///|
test "only an explicit complete-delivery contract counts a wholly absent batch" {
  let m = "0,A,B,0,0\n1,A,B,0,2\n2,A,B,?,0\n3,A,B,2147483647,1"
  let partial = compare_event_fixture("", "", m, "")
  assert_true(partial.is_clean())
  let full = compare_event_fixture("", "", m, "", coverage=true)
  assert_false(full.is_clean())
  assert_eq(full.incidents.map(i => i.evidence), [
    "missing_details", "unknown_totals", "missing_details",
  ])
  let batch = full.incidents[0].after.unwrap()
  assert_eq(batch.parent_lines, Some((3, 3)))
  assert_eq(batch.first_event_lines, None)
  assert_eq(batch.observed, [0, 0])
  assert_eq(batch.declared, [0, 2])
  assert_eq(full.incidents[1].action, "abstain")
  let unknown = compare_event_fixture(
    "",
    "",
    "1,A,B,1,0",
    ",A,B,A",
    coverage=true,
  )
  assert_eq(unknown.current.unkeyed_events, 1)
  assert_eq(unknown.incidents[0].action, "abstain")
  let p = audit_fixture("P", "id,l,r\n1,A,B")
  let d = audit_fixture("D", "id,actor\n1,A")
  let no_totals : EventAuditRule = {
    keys: ["id"],
    references: ["id"],
    parties: ["l", "r"],
    actor: "actor",
    totals: [],
  }
  assert_true(
    compare_event_audits(p, d, p, d, no_totals, require_coverage=true) is Err(_),
  )
  assert_true(
    compare_event_audits(p, d, p, d, { ..no_totals, actor: "bad", }) is Err(_),
  )
}

///|
test "counterpart hints preserve original evidence and never merge distinct identities" {
  let m = "1,A,B,1,0"
  let c = "1,A,B,A"
  let swap = compare_event_fixture("", "", "1,B,A,0,1", c)
  let a = swap.incidents[0]
  assert_eq((a.evidence, a.action), ("reversed_parties", "review_identity"))
  assert_eq(a.after.unwrap().status, "orphan")
  assert_eq(a.candidate_key, Some(["1", "B", "A"]))
  assert_false(swap.is_clean())
  let changed = compare_event_fixture(m, c, "2,A,B,1,0\n1,C,B,1,0", c)
  let b = changed.incidents[0]
  assert_eq(b.evidence, "changed_party")
  assert_eq(b.candidate_key, Some(["1", "C", "B"]))
  assert_eq(b.candidate_lines, Some((3, 3)))
  assert_eq(b.key, ["1", "A", "B"])
  // Multiple choices, a duplicate key, changed totals, a preexisting match,
  // another batch or a reverse that already has its own details.
  for
    current in [
      "1,C,B,1,0\n1,D,B,1,0", "1,C,B,1,0\n1,A,D,1,0", "1,B,A,0,1\n1,B,A,0,1", "1,C,B,0,1",
      "2,C,B,1,0",
    ] {
    let attempt = compare_event_fixture(m, c, current, c).incidents[0]
    assert_eq(attempt.candidate_key, None)
    assert_eq(attempt.action, "abstain")
  }
  let existing = compare_event_fixture(m + "\n1,C,B,1,0", c, "1,C,B,1,0", c)
  assert_eq(existing.incidents[0].action, "abstain")
  let occupied = compare_event_fixture(m, c, "1,B,A,0,1", c + "\n1,B,A,A")
  assert_eq(occupied.incidents[0].action, "abstain")
}

///|
test "unknown counts and ambiguous identities cannot establish total conflicts" {
  let result = compare_event_fixture(
    "", "", "1,A,B,0,0\n1,A,B,0,0\n2,A,B,,0\n3,A,B,0,0\n4,A,A,1,1", "1,A,B,A\n2,A,B,A\n3,A,B,C\n4,A,A,A",
  )
  assert_false(result.is_clean())
  assert_eq(result.current.ambiguous_keys, 1)
  assert_eq(result.incidents.map(i => i.phase), [
    "unverifiable", "unverifiable", "new", "unverifiable",
  ])
  assert_eq(result.incidents.map(i => i.action), [
    "abstain", "abstain", "review_actor", "abstain",
  ])
  assert_eq(
    result.incidents[2].after.unwrap().first_unknown_lines,
    Some((4, 4)),
  )
}

///|
test "two different old keys cannot both claim the same replacement parent" {
  let rows = "1,A,B,A\n1,D,B,D"
  let result = compare_event_fixture(
    "1,A,B,1,0\n1,D,B,1,0", rows, "1,C,B,1,0", rows,
  )
  assert_eq(result.incidents.length(), 2)
  for incident in result.incidents {
    assert_eq(incident.evidence, "ambiguous_counterpart")
    assert_eq(incident.action, "abstain")
    assert_eq(incident.candidate_key, None)
    assert_eq(incident.candidate_lines, None)
    assert_eq(incident.after.unwrap().status, "orphan")
  }
}
