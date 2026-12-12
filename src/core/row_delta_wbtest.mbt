///|
test "sparse coverage accounts for append, removal and replacement" {
  inspect(reusable_rows(100, 102, 3, 5, true), content="97")
  inspect(reusable_rows(10, 8, 6, 4, true), content="4")
  inspect(
    reusable_rows(2147483647, 2147483647, 1, 1, true),
    content="2147483646",
  )
  inspect(reusable_rows(0, 1, 0, 1, true), content="0")
}

///|
test "incomplete sets and uncertified rows are never reusable" {
  inspect(reusable_rows(100, 98, 1, 1, true), content="-1")
  inspect(reusable_rows(100, 100, 0, 0, false), content="-1")
  inspect(reusable_rows(100, 100, 101, 101, true), content="-1")
  inspect(reusable_rows(1, 1, -1, -1, true), content="-1")
  inspect(row_change_limit(0), content="256")
  inspect(row_change_limit(100000), content="10000")
  inspect(row_change_limit(10000000), content="100000")
}
