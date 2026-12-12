///|
fn cause_table(
  name : String,
  old : String,
  current : String,
) -> TraceTableInput {
  {
    name,
    before: LookupTable::from_csv("old", old).unwrap(),
    after: LookupTable::from_csv("current", current).unwrap(),
    keys: ["id"],
  }
}

///|
fn cause_review(
  current : String,
  stable_keys~ : Bool = true,
) -> MonitorCauseReview {
  let before = "id,g\n01,a\n02,a\n03,b\n"
  let sample : VolumeSample = {
    total: 3,
    partitions: [{ group: ["a"], count: 2, }, { group: ["b"], count: 1, }],
  }
  inspect_csv_delivery(
    [cause_table("items", before, "id,g\n" + current)],
    [],
    ["g"],
    [sample, sample],
    stable_keys~,
    min_history=2,
  )
  .unwrap()
  .explain()
  .unwrap()
}

///|
test "whole group requires the disappearance of every original key, excluding movement" {
  let gap = cause_review("03,b\n")
  assert_eq(gap.facts.all_keys_missing_groups, 1)
  assert_eq(gap.facts.disappeared_keys, 2)
  assert_eq(gap.findings.map(f => f.pattern), [
    "whole_group_missing", "contiguous_key_gap", "volume_drop",
  ])
  let mixed = cause_review("01,b\n03,b\n")
  assert_eq(mixed.facts.empty_groups, 1)
  assert_eq(mixed.facts.moved_keys, 1)
  assert_eq(mixed.facts.disappeared_keys, 1)
  assert_eq(mixed.facts.all_keys_missing_groups, 0)
  assert_false(mixed.findings.any(f => f.pattern == "whole_group_missing"))
  let movement = cause_review("01,b\n02,b\n03,b\n")
  assert_eq(movement.findings.map(f => f.pattern), [
    "group_movement", "volume_drop",
  ])
  let rotating = cause_review("01,b\n02,b\n03,b\n", stable_keys=false)
  assert_eq(rotating.findings.map(f => f.pattern), ["volume_drop"])
}

///|
test "equal totals alone cannot prove a key mapping or conceal conflicts" {
  let equal = cause_review("04,a\n05,a\n03,b\n")
  assert_eq(equal.facts.all_keys_missing_groups, 0)
  assert_eq(equal.findings.map(f => f.pattern), [
    "contiguous_key_gap", "equal_count_replacement",
  ])
  assert_true(equal.findings[1].hypothesis is Some(_))
  let conflicts = cause_review("04,a\n04,a\n,b\n")
  assert_eq(conflicts.facts.duplicate_keys, 1)
  assert_eq(conflicts.facts.blank_keys, 1)
  assert_false(
    conflicts.findings.any(f => f.pattern == "equal_count_replacement"),
  )
  let rotating = cause_review("04,a\n05,a\n03,b\n", stable_keys=false)
  assert_true(rotating.findings.is_empty())
}

///|
test "self comparison cannot date an unresolved reference" {
  let p = "id,g\n1,x"
  let c = "id,parent\nA,2"
  let report = inspect_csv_delivery(
    [cause_table("p", p, p), cause_table("c", c, c)],
    [{ parent: "p", child: "c", references: ["parent"], }],
    ["g"],
    [],
  ).unwrap()
  let first = report.explain().unwrap()
  assert_eq(first.findings.map(f => f.pattern), ["unresolved_without_baseline"])
  assert_eq(first.findings[0].hypothesis, None)
  let pair = report.explain(has_baseline=true).unwrap()
  assert_eq(pair.findings.map(f => f.pattern), ["already_missing"])
}

///|
test "watch overlap, hidden keys and multi-hop impact remain distinct" {
  let p = cause_table("p", "id,g\n1,a\n2,a", "id,g\n2,a\n2,a")
  let c = cause_table("c", "id,parent\nA,1\nB,2", "id,parent\nA,1\nB,2")
  let d = cause_table("d", "id,parent\nX,A", "id,parent\nX,A")
  let watch : ReferenceWatch = { relationship: 0, key: ["A"], }
  let delivery = inspect_csv_delivery(
    [p, c, d],
    [
      { parent: "p", child: "c", references: ["parent"], },
      { parent: "c", child: "d", references: ["parent"], },
    ],
    ["g"],
    [],
    watch=[watch, watch],
  ).unwrap()
  let report = delivery
    .explain(
      has_baseline=true,
      pending_missing_keys=[["2"]],
      resolved=1,
      recurring=1,
    )
    .unwrap()
  let f = report.facts
  assert_eq(f.unverified_missing_keys, 1)
  assert_eq(f.unverified_references, 1)
  assert_eq(f.target_removed, 1)
  assert_eq(f.ambiguous_target, 1)
  assert_eq(f.potential_rows, 1)
  assert_eq(f.active_count, 5)
  assert_true(report.findings.any(x => x.pattern == "issues_resolved"))
  assert_true(report.findings.any(x => x.pattern == "recurring"))
  assert_false(report.findings.any(x => x.pattern == "recovered"))
}

///|
test "fail closed on invalid counts and never reduce totals to the sample budget" {
  let base = cause_review("03,b\n").facts
  for
    invalid in [
      { ..base, rows: -1, },
      { ..base, recurring: 99, },
      { ..base, missing_sequences: 2, },
      { ..base, all_keys_missing_groups: 3, },
      { ..base, stable_keys: false, },
      { ..base, has_baseline: false, },
      { ..base, volume_ready: false, },
      { ..base, empty_groups: 2, },
      { ..base, potential_rows: 1, },
      { ..base, active_count: 0, },
      {
        ..base,
        target_removed: 2147483647,
        source_added: 2147483647,
        reference_changed: 2,
      },
    ] {
    assert_true(explain_monitor_causes(invalid) is Err(_))
  }
  let full = explain_monitor_causes({
    ..base,
    examples_truncated: true,
    old_rows: 1001,
    missing: 1000,
    disappeared_keys: 1000,
    missing_sequences: 500,
    active_count: 1002,
  }).unwrap()
  assert_eq(full.facts.missing_sequences, 500)
  assert_eq(full.findings.length(), 3)
}
