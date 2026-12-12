///|
fn packed_sort_test_records(records : Array[String]) -> Array[String] {
  let ends : Array[Int32] = []
  let mut end = 0
  for record in records {
    end += record.length()
    ends.push(end)
  }
  let output : Array[String] = []
  @core.sort_external_block(records.join(""), records.length(), i => ends[i], line => {
    output.push(line)
  }).unwrap()
  output
}

///|
test "packed external sort matches UTF-16 lexical order, not length or Unicode scalar order" {
  // U+10000 and U+1F600 precede U+E000 in UTF-16 code-unit order.
  assert_eq(
    packed_sort_test_records([
      "z", "é", "e\u0301", "e", "\uE000", "😀", "😀a", "a", "aa", "a", "a\u0000",
      "a\t", "A", "中", "\uFFFF", "𐀀",
    ]),
    [
      "A", "a", "a", "a\u0000", "a\t", "aa", "e", "e\u0301", "z", "é", "中", "𐀀",
      "😀", "😀a", "\uE000", "\uFFFF",
    ],
  )
}

///|
test "packed external sort preserves spans beyond 65536 code units" {
  let long_prefix = "x".repeat(65536)
  let shorter = long_prefix
  let low = long_prefix + "😀"
  let high = long_prefix + "\uE000"
  assert_eq(packed_sort_test_records([high, "z", low, shorter, low]), [
    shorter, low, low, high, "z",
  ])
}

///|
test "packed external sort validates the whole partition before writing" {
  for
    (block, count, ends) in [
      ("abc", -1, []),
      ("abc", 4, []),
      ("abc", 0, []),
      ("", 1, [0]),
      ("abc", 2, [0, 3]),
      ("abc", 2, [1, 1]),
      ("abc", 2, [2, 1]),
      ("abc", 2, [1, 4]),
      ("abc", 2, [1, 2]),
      ("🌊", 2, [1, 2]),
      ("A🌊B", 3, [1, 2, 4]),
    ] {
    let output : Array[String] = []
    assert_true(
      @core.sort_external_block(block, count, i => ends[i], line => {
        output.push(line)
      })
      is Err(_),
    )
    assert_true(output.is_empty())
  }
  assert_eq(packed_sort_test_records([]), [])
}
