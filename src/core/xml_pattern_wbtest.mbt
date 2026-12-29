///|
test "XSD anchors are literal, even at branch and group boundaries" {
  for
    (pattern, yes, no) in [
      ("^AB$", "^AB$", "AB"),
      ("^", "^", ""),
      ("$", "$", ""),
      ("^+", "^^", ""),
      ("$?", "$", "$$"),
      ("^(甲|乙)$", "^乙$", "乙"),
      ("^A|B$", "B$", "B"),
      ("(^A$)|(^B$)", "^A$", "A"),
      ("A^B$C", "A^B$C", "ABC"),
      ("[^$]+", "^AB", "A$B"),
      ("[\\^$]+", "^$^", "AB"),
      ("\\^P[$]", "^P$", "P"),
      ("\\\\$", "\\$", "\\"),
      ("[a-z-[aeiou]]+", "bc", "ab"),
      ("[+]?\\+?", "+", "-"),
      ("\\p{L}?", "乙", "乙乙"),
      ("\\p{IsGreek}", "Ω", "a"),
      ("\\p{IsGreekandCoptic}", "Ω", "a"),
      ("\\p{IsLatin-1Supplement}", "ü", "u"),
      ("\\p{IsCombiningMarksforSymbols}", "\u{20dd}", "a"),
      ("\\p{IsPrivateUse}", "\u{e001}", "a"),
      ("[-a]", "-", "0"),
      ("[a-]", "-", "0"),
      ("[a--[b]]", "-", "b"),
      ("[a--[a]]", "-", "a"),
      ("[\\--z]", "0", "|"),
      ("[!-\\-]", "-", "x"),
      ("[^a-[b]]", "c", "b"),
      ("[a-z-[a-[a]]]", "a", "1"),
      ("AB", "AB", "AB\n"),
    ] {
    let p = compile_field_pattern(pattern).unwrap()
    assert_eq(p.source, pattern)
    assert_true(p.matcher.execute(yes[:]) is Some(_))
    assert_true(p.matcher.execute(no[:]) is None)
  }
}

///|
test "Only the explicit reference policy accepts legacy outer anchors" {
  let schema =
    #|{"fields":[{"name":"code","constraints":{"pattern":"^AB$"}}]}
  let rows = [["AB"], ["^AB$"]]
  let json = input_from_json("t", "[[\"AB\"],[\"^AB$\"]]").unwrap()
  for policy in [FieldPolicy::StrictV1, Frictionless5, Reference5] {
    let table = policy.parse_table_schema(schema).unwrap()
    let errors = table.validate("t", ["code"], rows).errors
    let bad = if policy is Reference5 { 2 } else { 1 }
    assert_eq(errors.map(e => (e.code, e.field, e.row)), [
      ("pattern", "code", bad),
    ])
    assert_eq(table.validate_json("t", json).errors, errors)
    let stream = RowValidator::new("t", table, ["code"]).unwrap()
    for row in rows {
      stream.feed(row)
    }
    assert_eq(stream.finish().errors, errors)
    assert_eq(table.fields[0].pattern.unwrap().source, "^AB$")
  }
  let malformed =
    #|{"fields":[{"name":"code","constraints":{"pattern":"\\$"}}]}
  let legacy = FieldPolicy::Reference5.parse_table_schema(malformed).unwrap()
  assert_true(legacy.validate("t", ["code"], [["$"]]).errors.is_empty())
  for policy in [FieldPolicy::StrictV1, Frictionless5] {
    guard policy.parse_table_schema(malformed) is Err(errors) else {
      fail("Invalid escape was accepted")
    }
    assert_eq(errors.map(e => (e.code, e.field, e.row)), [
      ("descriptor", "code", 0),
    ])
  }
}

///|
test "XSD rejects non-grammar escapes, operators, and unsafe repeat expansion" {
  for
    source in [
      "\\$", "[\\$]", "\\q", "a??", "a+?", "a*?", "a{1,2}?", "a{,2}", "a{2,1}", "a{1}{2}",
      "a{99999999999999}", "(x{256}){257}", "a)", "(a", "a]", "a}", "(?:a)", "(?=a)",
      "\\p{IsBASIC-LATIN}", "\\p{IsHighSurrogates}", "\\P{Cs}", "[--z]", "[!--]",
      "[a---[b]]", "[a-b-c]", "\\p{IsBasic_Latin}", "\\p{IsBasic Latin}",
    ] {
    assert_true(compile_field_pattern(source) is Err(_))
  }
}

///|
test "XSD counts cross the backend repeat boundary on whole atoms" {
  for
    (atom, text) in [
      ("a", "a"),
      ("(xy|z)", "xy"),
      ("[甲乙]", "甲"),
      ("^", "^"),
    ] {
    let exact = compile_field_pattern(atom + "{257}").unwrap()
    let range = compile_field_pattern(atom + "{2,300}").unwrap()
    let unbounded = compile_field_pattern(atom + "{257,}").unwrap()
    for i in [0, 1, 2, 256, 257, 258, 300, 301] {
      let s = text.repeat(i)
      assert_eq(exact.matcher.execute(s[:]) is Some(_), i == 257)
      assert_eq(range.matcher.execute(s[:]) is Some(_), i >= 2 && i <= 300)
      assert_eq(unbounded.matcher.execute(s[:]) is Some(_), i >= 257)
    }
  }
}
