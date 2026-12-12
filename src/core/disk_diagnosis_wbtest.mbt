///|
test "disk alignment accounts for every conflicting row without pairing it" {
  let tally = []
  let events = []
  let cursor = CsvMergeCursor::new((group, kind) => tally.push((group, kind)), (
    kind,
    key,
    _,
    a,
    _,
    b,
  ) => events.push((kind, key, a, b)))
  cursor.feed("A", false, true, "north", "3")
  cursor.feed("A", false, false, "west", "1")
  cursor.feed("A", false, true, "south", "2")
  cursor.feed("B", false, false, "west", "4")
  cursor.feed("C", false, false, "north", "6")
  cursor.feed("C", false, true, "north", "2")
  cursor.finish()
  cursor.finish()
  assert_eq(events, [
    ("duplicate_key", "A", "1", "2"),
    ("missing", "B", "4", ""),
  ])
  assert_eq(tally, [
    ("south", "conflict_new"),
    ("west", "conflict_old"),
    ("north", "conflict_new"),
    ("west", "missing"),
    ("north", "unchanged"),
  ])
}

///|
test "disk loss alert uses wide, inclusive arithmetic" {
  let b : CsvGroupBalance = {
    group: ["G"],
    old_count: 2_000_000_000,
    new_count: 1_000_000_000,
    missing: 1_000_000_000,
    added: 0,
    moved_out: 0,
    moved_in: 0,
    conflict_old: 0,
    conflict_new: 0,
  }
  assert_true(b.alert(1, 50))
  assert_false(b.alert(1, 51))
  assert_eq(b.loss_reason(), "group_decreased")
}
