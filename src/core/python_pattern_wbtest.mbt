///|
fn python_pattern_matches(source : String, value : String) -> Bool {
  let compiled = compile_xml_schema_regex(source, legacy_anchors=true).unwrap()
  compiled.execute(value[:]) is Some(_)
}

///|
test "Python 3.12 shorthands use Unicode 15 including their complements" {
  for
    (kind, yes, no, count) in [
      ("w", "_é中Ⅵ⑵٢𐐀", "\u{301}😀- \u{1C89}\u{2EBF0}", 137936),
      ("d", "2٢２𝟚", "²ⅱ_\u{10D40}\u{116D0}\u{1E5FA}", 680),
      (
        "s", "\t\r\n \u{1C}\u{85}\u{A0}\u{2000}\u{3000}", "\u{180e}\u{200B}\u{FEFF}a",
        29,
      ),
    ] {
    let ranges = python_ranges(kind.to_array()[0])
    let mut size = 0
    for (lo, hi) in ranges {
      size += hi - lo + 1
    }
    assert_eq(size, count)
    let positive = compile_xml_schema_regex("\\" + kind, legacy_anchors=true).unwrap()
    let negative = compile_xml_schema_regex(
      "[\\" + kind.to_upper() + "]",
      legacy_anchors=true,
    ).unwrap()
    for (chars, expected) in [(yes, true), (no, false)] {
      for c in chars {
        let s = c.to_string()
        assert_eq(positive.execute(s[:]) is Some(_), expected)
        assert_eq(negative.execute(s[:]) is Some(_), !expected)
      }
    }
  }
  assert_true(python_pattern_matches("[^\\W\\d]+", "α_Ⅲ"))
  assert_false(python_pattern_matches("[^\\W\\d]+", "中１"))
  assert_true(python_pattern_matches("\\p{Nd}", "\u{10D40}"))
  assert_true(
    compile_field_pattern("\\d").unwrap().matcher.execute("\u{10D40}")
    is Some(_),
  )
}

///|
test "Python outer match, grouped branches, zero-width end and terminal LF" {
  for
    (pattern, yes, no) in [
      ("^A|B$", "AB", "CB"),
      ("a|b", "ab", "ba"),
      ("^a$|^b$", "a\n", "ab"),
      ("^(a$|b)", "b\n", "b\n\n"),
      ("(^a|b$)", "a\n", "ab"),
      ("A", "A\n", "A\r\n"),
      ("", "\n", "\n\n"),
      ("^^$$", "\n", "\r\n"),
      ("\\Aabc\\Z", "abc", "abc\n"),
      ("a$\\Z", "a", "a\n"),
      ("a$\\n", "a\n", "a"),
      ("$^", "\n", "a\n"),
      ("^$^\\n", "\n", "\n\n"),
      ("(a$|b)\\n", "a\n", "a\n\n"),
      ("a$\\s\\Z", "a\n", "a "),
      ("a$[\\s\\S]{1,2}", "a\n", "a\nx"),
      ("(?:a|$|\\n){3}", "a\n", "b\n"),
      ("(?:a$|\\n)+", "a\n", "aa"),
      ("($\\n|a){2,3}", "a\n", "\na"),
      ("a\\n$", "a\n\n", "a"),
      (".", "\r", "\n"),
      (".", "🙂", "🙂🙂"),
      ("[^^$]", "a", "$"),
      ("\\\\$", "\\", "\\$"),
      ("\\^P\\$", "^P$", "^P"),
      ("[\\$]", "$", "x"),
    ] {
    assert_true(python_pattern_matches(pattern, yes), msg=pattern)
    assert_false(python_pattern_matches(pattern, no), msg=pattern)
  }
  assert_false(python_pattern_matches("A^B$C", "ABC"))
  assert_false(python_pattern_matches("a$b", "ab"))
}

///|
test "Python character classes, literal punctuation, groups and quantifiers" {
  for
    (source, yes, no) in [
      ("[a-b-c]", "-", "d"),
      ("[a-z-b]", "-", "0"),
      ("[--z]", "3", "|"),
      ("[]a-]", "]", "b"),
      ("[^]]", "q", "]"),
      ("a}", "a}", "a"),
      ("a{x}", "a{x}", "a"),
      ("a]", "a]", "a"),
      ("\\$\\d{1,3}(?:,\\d{3})*\\.\\d{2}", "$1,234.00", "$1,23.00"),
      ("(?:A|B)-[\\w.-]{2,6}?", "B-甲_2", "B-😀"),
      ("a??b+?c*?", "abcc", "ac"),
      ("a{,2}", "", "aaa"),
      ("a{,}", "aaa", "b"),
      ("a{0}", "", "a"),
      ("(?:🙂|ab){257,259}", "🙂".repeat(257), "ab".repeat(260)),
      ("\\x24\\u03A9\\U0001F600", "$Ω😀", "Ω😀"),
      ("\\0\\044[\\11]", "\u{0}$\t", "0$\t"),
      ("\\a[\\b]\\f\\v", "\u{7}\u{8}\u{C}\u{B}", "abfv"),
      ("\\(a\\)\\:\\ \\!", "(a): !", "(a):!"),
      ("[a-z-[aeiou]]+", "b]]", "bc"),
      ("[^a-[b]]", "c", "b"),
      ("[a-z-[a-[a]]]", "a", "1"),
      ("\\p{IsBASIC-LATIN}", "a", "Ω"),
      ("\\p{IsBasic_Latin}", "a", "Ω"),
      ("\\p{IsBasic Latin}", "a", "Ω"),
      ("\\P{IsGREEK_and-coptic}", "a", "Ω"),
      ("\\p{IsCombining Marks For Symbols}", "\u{20dd}", "x"),
      ("\\p{IsPrivateUse}", "\u{e001}", "a"),
      ("\\p{IsCyrillicSupplementary}", "\u{0500}", "a"),
      ("\\p{IsASCII}", "x", "Ω"),
    ] {
    assert_true(python_pattern_matches(source, yes), msg=source)
    assert_false(python_pattern_matches(source, no), msg=source)
  }
}

///|
test "Python regular fast path rejects malformed rules and delegates advanced syntax" {
  for
    source in [
      "[",
      "[]",
      "[a--z]",
      "[\\w-z]",
      "[x-\\D]",
      "[z-a]",
      "(a",
      "a)",
      "(?=a)a",
      "(?!x)",
      "(?i:a)",
      "(?P<name>abc)",
      "(a)\\1",
      "\\b",
      "\\B",
      "\\q",
      "\\",
      "\\x",
      "\\xzz",
      "\\400",
      "[\\777]",
      "\\uD800",
      "\\U00110000",
      "\\UFFFFFFFF",
      "\\P{IsNotABlock}",
      "\\p{IsBASIClAT1N}",
      "\\p{IsKhmer}",
      "\\P{Cs}",
      "\\P{IsHighSurrogates}",
      "\\p{no}",
      "\\p{IsGreek",
      "a**",
      "a++",
      "^+",
      "$?",
      "a{3,2}",
      "a{1,2}{2}",
      "a{,2}{1}",
      "a{99999999999999}",
      "(x{256}){257}",
      "(a$){65536}",
      "(x{40000}$)",
      "(".repeat(65) + "x" + ")".repeat(65),
    ] {
    assert_true(
      compile_xml_schema_regex(source, legacy_anchors=true) is Err(_),
      msg=source,
    )
  }
}

///|
test "Only verified UCD aliases receive an XSD spelling suggestion" {
  for spelling in ["IsBASIC-LATIN", "IsBasic_Latin", "IsASCII"] {
    let bad = compile_field_pattern("\\p{" + spelling + "}").unwrap_err()
    assert_true(bad.contains("Use IsBasicLatin"))
  }
  let unknown = compile_field_pattern("\\P{IsBASICLAT1N}").unwrap_err()
  assert_true(unknown.contains("IsBASICLAT1N"))
  assert_false(unknown.contains("Use Is"))
  assert_true(
    compile_xml_schema_regex("^x{65536}$", legacy_anchors=true) is Ok(_),
  )
}
