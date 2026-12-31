///|
test "Python ignore case closes a scalar class in every direction" {
  for
    group in [
      "Iiİı", "KkK", "Ssſ", "Σςσ", "Μμµ", "ßẞ", "Ꭰꭰ", "𐐀𐐨",
      "Θθϑϴ",
    ] {
    let expected = normalize_ranges(
      group.to_array().map(c => (c.to_int(), c.to_int())),
    )
    for a in group {
      for b in group {
        assert_true(python_case_equal(a, b))
      }
      assert_eq(python_case_ranges([(a.to_int(), a.to_int())]), expected)
    }
  }
  assert_false(python_case_equal('ß', 's'))
  assert_false(python_case_equal('é', 'e'))
  assert_false(python_case_equal('𐐀', '𐐩'))
}

///|
test "Python ignore case expands the positive set and normalizes the union" {
  assert_eq(python_case_ranges([]), [])
  assert_eq(python_case_ranges(unicode_scalar_ranges), unicode_scalar_ranges)
  assert_eq(python_case_ranges([(97, 122), (65, 90), (75, 75)]), [
    (65, 90),
    (97, 122),
    (0x130, 0x131),
    (0x17F, 0x17F),
    (0x212A, 0x212A),
  ])
  // U+1C89 was unassigned in CPython 3.12 (Unicode 15.0).
  assert_eq(python_case_ranges([(0x1C89, 0x1C89)]), [(0x1C89, 0x1C89)])
}
