///|
fn count_fixture(
  name : String,
  header : Array[String],
  by : Array[String],
  rows : Array[Array[String]],
) -> GroupCountAccumulator {
  let groups = GroupCountAccumulator::new(name, header, by).unwrap()
  for row in rows {
    groups.feed(row).unwrap()
  }
  groups
}

///|
test "equal global totals can hide a missing group and a partial batch loss" {
  let header = ["trip", "stop"]
  let old = count_fixture("before", header, ["trip"], [
    ["001", "X"],
    ["1", "X"],
    ["001", "Y"],
    ["001", "Z"],
    ["T", "Z"],
  ])
  let new = count_fixture("after", ["stop", "trip"], ["trip"], [
    ["Z", "001"],
    ["X", "001"],
    ["Z", "T"],
    ["A", "T"],
    ["W", "Q"],
  ])
  let report = compare_group_counts(old, new).unwrap()
  assert_eq((report.old_rows, report.new_rows), (5, 5))
  assert_eq((report.old_groups, report.new_groups), (3, 3))
  assert_eq(report.unchanged_groups, 0)
  assert_eq(report.alert_count, 2)
  assert_false(report.is_clean())
  assert_eq(
    report.changes.map(c => {
      (c.key[0], c.kind, c.old_count, c.new_count, c.delta, c.alert)
    }),
    [
      ("001", "decreased", 3, 2, -1, true),
      ("1", "disappeared", 1, 0, -1, true),
      ("Q", "added", 0, 1, 1, false),
      ("T", "increased", 1, 2, 1, false),
    ],
  )
}

///|
test "inclusive exact thresholds use the old count and preserve small changes" {
  let a = count_fixture("old", ["k"], ["k"], [["t"], ["t"], ["t"], ["t"], ["x"]])
  let b = count_fixture("new", ["k"], ["k"], [["t"], ["t"], ["t"]])
  for
    (min_loss, min_percent, alerts) in [
      (1, 25, 2),
      (1, 26, 1),
      (2, 25, 0),
      (1, 100, 1),
    ] {
    let report = compare_group_counts(a, b, min_loss~, min_percent~).unwrap()
    assert_eq(report.alert_count, alerts)
    assert_eq(report.changes.length(), 2)
  }
  // Cross products can overflow 32-bit arithmetic. Model a large already-fed group.
  let large = GroupCountAccumulator::new("baseline", ["k"], ["k"]).unwrap()
  large.rows = 2000000000
  large.counts[["t"]] = large.rows
  let half = GroupCountAccumulator::new("current", ["k"], ["k"]).unwrap()
  half.rows = 1000000000
  half.counts[["t"]] = half.rows
  assert_eq(
    compare_group_counts(large, half, min_percent=50).unwrap().alert_count,
    1,
  )
  half.rows += 1
  half.counts[["t"]] = half.rows
  assert_eq(
    compare_group_counts(large, half, min_percent=50).unwrap().alert_count,
    0,
  )
  for (min_loss, min_percent) in [(0, 0), (1, -1), (1, 101)] {
    assert_true(compare_group_counts(a, b, min_loss~, min_percent~) is Err(_))
  }
}

///|
test "grouping uses tuple boundaries and textual identifiers regardless of row order" {
  let a = count_fixture("a", ["route", "trip"], ["route", "trip"], [
    ["A,B", "C"],
    ["A", "B,C"],
    [" A", "B,C"],
    ["A", "001"],
    ["A", "1"],
  ])
  let b = count_fixture("b", ["trip", "route"], ["route", "trip"], [
    ["1", "A"],
    ["001", "A"],
    ["B,C", " A"],
    ["B,C", "A"],
    ["C", "A,B"],
  ])
  let r = compare_group_counts(a, b).unwrap()
  assert_eq((r.unchanged_groups, r.old_groups, r.new_groups), (5, 5, 5))
  assert_true(r.is_clean() && r.changes.is_empty())
  let reversed = GroupCountAccumulator::new("b", ["trip", "route"], [
    "trip", "route",
  ]).unwrap()
  assert_true(compare_group_counts(a, reversed) is Err(_))
}

///|
test "an invalid row prevents comparing a partially counted snapshot" {
  let good = count_fixture("old.csv", ["trip", "name"], ["trip"], [["A", "ok"]])
  let incomplete = GroupCountAccumulator::new("new.csv", ["trip", "name"], [
    "trip",
  ]).unwrap()
  incomplete.feed(["A", "ok"]).unwrap()
  let problem = "new.csv: data row 2 (CSV lines 3-4): empty grouping column trip"
  assert_eq(
    incomplete.feed(["", "two\nlines"], start_line=3, end_line=4),
    Err(problem),
  )
  assert_eq(incomplete.feed(["B", "after"]), Err(problem))
  assert_eq(compare_group_counts(good, incomplete).unwrap_err(), problem)
  assert_eq(compare_group_counts(incomplete, good).unwrap_err(), problem)
  let malformed = GroupCountAccumulator::new("new.csv", ["trip"], ["trip"]).unwrap()
  assert_eq(
    malformed.feed(["T", ""], start_line=2, end_line=2),
    Err("new.csv: data row 1 (CSV line 2): unexpected number of columns"),
  )
  for
    (header, by) in [
      (["trip"], []),
      (["trip"], ["xx"]),
      (["trip"], ["trip", "trip"]),
      (["trip", "trip"], ["trip"]),
      ([" ", "trip"], ["trip"]),
    ] {
    assert_true(GroupCountAccumulator::new("csv", header, by) is Err(_))
  }
}

///|
test "empty snapshots are valid and report snapshots do not expose mutable index keys" {
  let by = ["trip"]
  let empty = GroupCountAccumulator::new("old", ["trip"], by).unwrap()
  let current = GroupCountAccumulator::new("new", ["trip"], by).unwrap()
  by[0] = "edited"
  let none = compare_group_counts(empty, current).unwrap()
  assert_eq(none.group_by, ["trip"])
  assert_eq((none.old_rows, none.new_rows, none.alert_count), (0, 0, 0))
  current.feed(["T1"]).unwrap()
  let added = compare_group_counts(empty, current).unwrap()
  assert_true(added.is_clean())
  added.changes[0].key[0] = "mutated"
  added.group_by[0] = "also mutated"
  let lost = compare_group_counts(current, empty).unwrap()
  assert_eq(
    (lost.group_by, lost.changes[0].key, lost.alert_count),
    (["trip"], ["T1"], 1),
  )
}
