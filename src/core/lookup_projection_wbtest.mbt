///|
test "projection preserves input spans and owns retained cells" {
  let keys = ["id", "price"]
  let builder = LookupProjection::new("sales", keys)
  keys[0] = "bad"
  assert_true(builder.push(["notes", "price", "id"], 1, 2))
  let row = ["", "3", "004"]
  assert_true(builder.push(row, 3, 5))
  row[1] = "7"
  assert_true(builder.push(row, 6, 6))
  let t = builder.finish().unwrap()
  assert_false(builder.push(row, 7, 7))
  assert_eq(t.table.header, ["id", "price"])
  assert_eq(t.table.rows.materialize(), [["004", "3"], ["004", "7"]])
  assert_eq(t.spans, [(1, 2), (3, 5), (6, 6)])
}

///|
test "projection rejects missing, duplicate and invalid fields, widths and overlaps" {
  for keys in [[], ["none"], ["v", "v"]] {
    let p = LookupProjection::new("t", keys)
    assert_false(p.push(["id", "v"], 1, 1))
    assert_true(p.finish() is Err(_))
  }
  for
    (cells, first, last) in [
      (["1"], 2, 2),
      (["1", "2"], 1, 3),
      (["1", "2"], 3, 2),
    ] {
    let p = LookupProjection::new("t", ["id"])
    assert_true(p.push(["id", "v"], 1, 1))
    assert_false(p.push(cells, first, last))
    assert_true(p.finish() is Err(_))
  }
}
