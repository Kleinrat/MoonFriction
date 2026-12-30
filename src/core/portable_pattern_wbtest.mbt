///|
test "canonicalization edits only parsed XML block aliases" {
  let source = "🙂[\\p{IsBASIC-LATIN}\\P{IsGreek_Extended}]{01,02}|(\\p{L}\\p{IsGreek})"
  let canonical = "🙂[\\p{IsBasicLatin}\\P{IsGreekExtended}]{01,02}|(\\p{L}\\p{IsGreek})"
  assert_eq(canonical_pattern(source), Ok(canonical))
  assert_eq(canonical_pattern(canonical), Ok(canonical))
  assert_true(portable_pattern(source) is Err(_))
  assert_eq(
    portable_pattern(source, normalize_blocks=true),
    portable_pattern(canonical),
  )
  // Two backslashes leave the p literal, three start an actual property.
  let literal = "[\\\\p{IsBASIC-LATIN}]"
  assert_eq(canonical_pattern(literal), Ok(literal))
  assert_eq(
    canonical_pattern("\\\\\\p{IsBASIC-LATIN}"),
    Ok("\\\\\\p{IsBasicLatin}"),
  )
}

///|
test "portable bodies preserve scalar sets, operators, counts and alternatives" {
  assert_eq(portable_pattern("[^a-[b]]"), Ok("[^ab]"))
  assert_eq(portable_pattern("[a-z-[a-[a]]]"), Ok("[a-z]"))
  assert_eq(portable_pattern("ab|cd"), Ok("(ab|cd)"))
  assert_eq(portable_pattern("(ab|cd){257,}"), Ok("(ab|cd){257,}"))
  assert_eq(portable_pattern("a{" + "0".repeat(4300) + "2}"), Ok("a{2}"))
  for
    (source, yes, no) in [
      ("[a-[a]]?", "", "a"),
      ("[a-[a]]|x", "x", ""),
      ("[\\s\\S]+", "a\n🙂", ""),
      ("[\u{d7ff}-\u{e000}]+", "\u{d7ff}\u{e000}", "a"),
      ("[\\--\\]]+", "-\\]", "^"),
      ("[\\[\\]\\^\\-\\\\]+", "[]^-\\", "a"),
      ("^+$|a", "^^$", "^"),
      ("(a|b){257}", "a".repeat(257), "a".repeat(256)),
      ("a\\|b|\\(\\+\\)\\.", "(+).", "a"),
      (".+", "a🙂", "a\r"),
      ("\\s+", "\n\t\r ", "\u{00a0}"),
      ("\\n+", "\n\n", "\r"),
      ("\\p{IsBasicLatin}", "\u{0}", "\u{80}"),
      ("\\p{L}+", "中文", "中文\n"),
      ("\\P{L}+", "🙂_", "中"),
      ("\\w+\\W", "🙂_", "_🙂"),
      ("\\i\\c*", "α-1", "1α"),
      ("[\\d-[0-9]]", "٢", "2"),
      ("[a-z-[a-[a]]]", "a", "a\n"),
    ] {
    let body = portable_pattern(source).unwrap()
    let strict = python_export_pattern(source).unwrap()
    let python = compile_xml_schema_regex(strict, legacy_anchors=true).unwrap()
    assert_true(python.execute(yes[:]) is Some(_))
    assert_true(python.execute(no[:]) is None)
    for pattern in [source, body] {
      let p = compile_xml_schema_regex(pattern, legacy_anchors=false).unwrap()
      assert_true(p.execute(yes[:]) is Some(_))
      assert_true(p.execute(no[:]) is None)
    }
  }
}

///|
test "portable conversion never falls back to Python parsing" {
  for
    source in [
      "\\p{IsUnknownExample}",
      "\\P{IsHighSurrogates}",
      "\\p{Cs}",
      "\\p{l}",
      "\\$",
      "(?:a)",
      "a+?",
      "a{1,2}{2}",
      "a{3,2}",
      "[b-a]",
      "a)",
      "(a",
      "(x{256}){257}",
      "\\p{L}".repeat(100),
    ] {
    assert_true(portable_pattern(source, normalize_blocks=true) is Err(_))
    assert_true(canonical_pattern(source) is Err(_))
  }
  let deep = "(".repeat(64) + "x" + ")".repeat(64)
  assert_eq(portable_pattern(deep), Ok(deep))
  assert_true(portable_pattern(deep + "|x") is Err(_))
}
