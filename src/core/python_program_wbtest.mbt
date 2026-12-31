///|
test "ordered Python rules use captures, commitments and scoped flags" {
  for
    (rule, yes, no) in [
      ("(?=(a+))\\1b", "aab", "aba"),
      ("(?!000)\\d{3}", "012", "000"),
      ("(?i:[a-z]+)-(?-i:X)", "İſK-X", "Ab-x"),
      ("(?i:ab(?-i:X)c)", "ABXC", "ABxC"),
      ("(?i:[^k])", "甲", "K"),
      ("(?i:(a)\\1)", "Aa", "Ab"),
      ("([甲乙])\\1\\101", "甲甲A", "甲乙A"),
      ("(a)?(b)\\2", "bb", "ab"),
      ("\\bABC\\b.", "ABC😀", "ABC中"),
      ("A\\B.", "A中", "A!"),
      ("(a|ab){1}+b", "ab", "abb"),
      ("a++b", "aab", "aa"),
      ("(?=x)x|y", "x123", "y123"),
      ("(?i:ab)", "AB\n", "AB\n\n"),
    ] {
    let compiled = PatternMode::Python.compile(rule).unwrap()
    assert_true(compiled.matches(yes) == Ok(true), msg=rule)
    assert_true(compiled.matches(no) == Ok(false), msg=rule)
  }
  assert_true(
    PatternMode::Python.compile("a++a").unwrap().matches("aaa") == Ok(false),
  )
  assert_true(
    PatternMode::Python.compile("a+a").unwrap().matches("aaa") == Ok(true),
  )
  assert_true(
    PatternMode::Python.compile("(?=a)a").unwrap().matcher.execute("a") is None,
  )
}

///|
test "subtraction is not Python set arithmetic and export restores XSD verdicts" {
  let src = "[A-Z-[IO]]{2}\\d{2}"
  let standard = PatternMode::Xsd.compile(src).unwrap()
  let reader = PatternMode::Python.compile(src).unwrap()
  let delivered = PatternMode::Python
    .compile(python_export_pattern(src).unwrap())
    .unwrap()
  for
    (value, xsd, python) in [
      ("AB05", true, false),
      ("AB０５", true, false),
      ("IO05", false, false),
      ("AB05\n", false, false),
      ("A]]05", false, true),
    ] {
    assert_true(standard.matches(value) == Ok(xsd))
    assert_true(reader.matches(value) == Ok(python))
    assert_true(delivered.matches(value) == Ok(xsd))
  }
}

///|
test "bad reference, unsupported group and expansion limit remain distinct" {
  for
    (rule, hint) in [
      ("(a)\\2", "Invalid Python reference"),
      ("(\\1)", "Invalid Python reference"),
      ("\\9", "Invalid Python reference"),
      ("(?P<id>a)(?P<id>b)", "Duplicate Python group"),
      ("(?<=a+)b", "fixed-width"),
      ("(?R)", "Unsupported Python group"),
      ("(?=a", "Unclosed Python group"),
      ("(?=x)(x{256}){257}", "expansion budget"),
      ("(?i:abc)++?", "Unexpected Python repetition"),
      ("(?=x)" + "(".repeat(65) + "x" + ")".repeat(65), "nesting"),
    ] {
    let msg = PatternMode::Python.compile(rule).unwrap_err()
    assert_true(msg.contains(hint), msg=rule + msg)
  }
  let rule = "(?!((a|aa)+)z)a+"
  assert_true(
    PatternMode::Python.compile(rule).unwrap().matches("a".repeat(42)) ==
    Err(PythonExecLimit),
  )
  let schema = FieldPolicy::StrictV1
    .with_patterns(Python)
    .parse_table_schema(
      (
        #|{"fields":[{"name":"sku","type":"string","constraints":{"pattern":"(?!((a|aa)+)z)a+"}}]}
      ),
    )
    .unwrap()
  let report = schema.validate("codes", ["sku"], [
    ["a"],
    ["a".repeat(42)],
    ["z"],
  ])
  assert_true(
    report.errors.map(e => (e.row, e.code)) ==
    [(2, "pattern-limit"), (3, "pattern")],
  )
}
