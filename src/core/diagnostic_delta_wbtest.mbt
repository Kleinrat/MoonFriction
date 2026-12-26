///|
test "diagnostic pairing is a multiset independent of physical order and paths" {
  fn item(row : Int32, cells : Array[String]) -> RecordFinding {
    {
      identity: cells,
      diagnostic: {
        resource: row.to_string(),
        row,
        field: "n",
        code: "type",
        message: "invalid",
      },
    }
  }
  let a = item(1, ["a", "b,c"])
  let b = item(2, ["a,b", "c"])
  let old = [a, b, a]
  let now = [item(3, b.identity), b, item(4, a.identity)]
  let delta = compare_diagnostics(old, now, before_total=3L, after_total=3L).unwrap()
  assert_eq(delta, { introduced: [1], persistent: [0, 2], absent: [2], })
  assert_true(
    compare_diagnostics(old, now, before_total=4L, after_total=3L) is Err(_),
  )
  assert_true(
    compare_diagnostics(old, now, before_total=3L, after_total=4L) is Err(_),
  )
  assert_eq(old.length(), 3)
}
