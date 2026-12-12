///|
test "lookup index retains full keys across collisions and resizes" {
  let index = LookupIndex::new()
  for i in 0..<129 {
    // Force identical full hashes even if the runtime randomizes its seed.
    index.insert(["A", i.to_string()], -12345, i + 2, i + 3)
  }
  for i in 0..<129 {
    let key = ["A", i.to_string()]
    assert_eq(index.find(key, -12345), i)
    assert_eq(index.raw(i, 2), key)
    assert_eq(index.pages[i / index.capacity].starts[i % index.capacity], i + 2)
  }
  assert_eq(index.find(["A", "00"], -12345), -1)
  assert_eq(index.find(["A1", "2"], -12345), -1)
}

///|
test "reusable tuple buffers and unused trimmed originals survive finalization" {
  let acc = LookupAccumulator::new(2, trim_keys=true).unwrap()
  let row = [" B ", " 02 "]
  acc.feed(row, master=true, start_line=2, end_line=3).unwrap()
  row[0] = " A "
  acc.feed(row, master=true, start_line=4, end_line=4).unwrap()
  row[0] = "A"
  acc.feed(row, master=true, start_line=5, end_line=6).unwrap()
  acc.feed(row, master=false, start_line=2, end_line=2).unwrap()
  row[1] = "2"
  acc.feed(row, master=false, start_line=3, end_line=3).unwrap()
  row[0] = "C"
  let report = acc.finish().unwrap()
  assert_eq(report.unused_master_keys.examples[0].key, [" B ", " 02 "])
  assert_eq(report.ambiguous_reference.examples[0].master_lines, [
    (4, 4),
    (5, 6),
  ])
  assert_eq(report.missing_reference.examples[0].key, ["A", "2"])
  assert_eq(report.unused_master_keys.count, 1)
  assert_eq(acc.finish().unwrap().unused_master_keys.count, 1)
  assert_true(acc.feed(row, master=false, start_line=4, end_line=4) is Err(_))
}

///|
test "invalid feeds poison reconciliation rather than returning partial results" {
  assert_true(LookupAccumulator::new(0) is Err(_))
  assert_true(LookupAccumulator::new(1, max_examples=-1) is Err(_))
  for
    (master, key, start, last) in [
      (true, ["a"], 3, 3),
      (false, [], 3, 3),
      (false, ["b"], 0, 2),
      (false, ["c"], 4, 3),
    ] {
    let acc = LookupAccumulator::new(1, max_examples=0).unwrap()
    acc.feed(["a"], master=false, start_line=2, end_line=2).unwrap()
    assert_true(
      acc.feed(key, master~, start_line=start, end_line=last) is Err(_),
    )
    assert_true(acc.finish() is Err(_))
  }
}

///|
test "paged reconciliation keeps all bits, duplicate spans and ordered samples" {
  let words = LookupWords::new(6, 255)
  let values = [-2147483648, -2147483647, -1, 0, 255, 2147483647]
  for i, v in values {
    assert_eq(words[i], -1)
    words[i] = v
  }
  for i, v in values {
    assert_eq(words[i], v)
  }
  let acc = LookupAccumulator::new(1, max_examples=3).unwrap()
  for i in 0..<2050 {
    acc
    .feed([i.to_string()], master=true, start_line=i + 1, end_line=i + 1)
    .unwrap()
  }
  for i in [1023, 1024, 2048] {
    acc
    .feed(
      [i.to_string()],
      master=true,
      start_line=2147483646,
      end_line=2147483647,
    )
    .unwrap()
  }
  for i in 0..<2049 {
    if i != 1022 && i != 1025 {
      acc
      .feed([i.to_string()], master=false, start_line=i + 1, end_line=i + 1)
      .unwrap()
    }
  }
  let r = acc.finish().unwrap()
  assert_eq(r.matched, 2044)
  assert_eq(r.unused_master_keys.examples.map(x => x.key[0]), [
    "1022", "1025", "2049",
  ])
  for i, line in [1024, 1025, 2049] {
    assert_eq(r.ambiguous_reference.examples[i].master_lines, [
      (line, line),
      (2147483646, 2147483647),
    ])
  }
}

///|
test "one very wide tuple can fill a page without losing the last component" {
  let index = LookupIndex::new()
  let row = Array::make(4097, "地区")
  index.insert(row, -2147483648, 1, 1)
  row[4096] = "😀"
  index.insert(row, -2147483648, 2, 2)
  assert_eq(index.find(row, -2147483648), 1)
  assert_eq(index.raw(0, 4097)[4096], "地区")
}

///|
test "short IDs preserve lengths, long and Unicode fallbacks and sparse spans" {
  let idx = LookupIndex::new()
  let ids = [
    "0", "00", "0\u{0}", "\u{0}0", "000000000001", "0000000000001", "😀", "中",
    "\u{0}", "a", "š", "a\n",
  ]
  for i, key in ids {
    idx.insert([key], 17, i + 1, if i == 4 { i + 2 } else { i + 1 })
  }
  for i, key in ids {
    assert_eq(idx.find([key], 17), i)
    assert_eq(idx.raw(i, 1), [key])
    let page = idx.pages[0]
    page.starts[i] = -page.starts[i]
    assert_eq(page.end_line(i), if i == 4 { i + 2 } else { i + 1 })
  }
  assert_eq(idx.find(["000"], 17), -1)
  assert_eq(idx.find(["\u{0130}"], 17), -1)
}
