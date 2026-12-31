///|
test "counted runs include both bounds and count supplementary scalars once" {
  let digits : CountNode = Repeat(Ranges([(48, 57)]), 1, Some(100000))
  let run = "80".repeat(50000)
  assert_eq(digits.matches(run, false), Ok(true))
  assert_eq(digits.matches(run + "0", false), Ok(false))
  assert_eq(digits.matches("", false), Ok(false))
  assert_eq(digits.matches("0６", false), Ok(false))
  let dot : CountNode = Repeat(
    Ranges(subtract_ranges(unicode_scalar_ranges, [(10, 10), (13, 13)])),
    0,
    Some(100000),
  )
  let wide = "🧪".repeat(100000)
  assert_eq(dot.matches(wide, false), Ok(true))
  assert_eq(dot.matches(wide + "🧪", false), Ok(false))
  assert_eq(dot.matches("x\ry", false), Ok(false))
  assert_eq(dot.matches("x\n", false), Ok(false))
  assert_eq(dot.matches("", false), Ok(true))
  let a : CountNode = Ranges([(97, 97)])
  let bounded : CountNode = Repeat(a, 0, Some(65537))
  assert_eq(bounded.matches("a".repeat(65537), false), Ok(true))
  assert_eq(bounded.matches("a".repeat(65538), false), Ok(false))
  assert_eq(
    CountNode::Repeat(a, 2147483647, None).matches("a", false),
    Ok(false),
  )
}

///|
test "counted nested branches keep offsets separate and preserve holes" {
  let x : CountNode = Ranges([(120, 120)])
  let y : CountNode = Ranges([(121, 121)])
  let z : CountNode = Ranges([(122, 122)])
  let choice : CountNode = Choice([Chain([x, y]), z])
  let word : CountNode = Chain([
    Repeat(choice, 2, Some(70000)),
    Ranges([(33, 33)]),
  ])
  assert_eq(word.matches("xy!", false), Ok(false))
  assert_eq(word.matches("zxy!", false), Ok(true))
  assert_eq(word.matches("xy".repeat(70000) + "!", false), Ok(true))
  assert_eq(word.matches("z".repeat(70001) + "!", false), Ok(false))
  let ambiguous : CountNode = Repeat(
    Choice([x, Chain([x, x])]),
    100000,
    Some(100000),
  )
  assert_eq(ambiguous.matches("x".repeat(200000), false), Ok(true))
  assert_eq(ambiguous.matches("x".repeat(200001), false), Ok(false))
  let holes : CountNode = Repeat(
    Choice([Chain([x, x]), Chain([x, x, x, x])]),
    2,
    Some(3),
  )
  for i in 0..<=14 {
    assert_eq(
      holes.matches("x".repeat(i), false),
      Ok(i >= 4 && i <= 12 && i % 2 == 0),
    )
  }
}

///|
test "counted empty iterations do not exhaust large required counts" {
  let x : CountNode = Ranges([(120, 120)])
  let opt : CountNode = Repeat(x, 0, Some(1))
  let nullable : CountNode = Chain([
    Repeat(opt, 70000, Some(70000)),
    Ranges([(90, 90)]),
  ])
  assert_eq(nullable.matches("Z", false), Ok(true))
  assert_eq(nullable.matches("x".repeat(70000) + "Z", false), Ok(true))
  assert_eq(nullable.matches("x".repeat(70001) + "Z", false), Ok(false))
  let exact : CountNode = Repeat(
    Choice([Chain([]), x]),
    2147483647,
    Some(2147483647),
  )
  assert_eq(exact.matches("xxx", false), Ok(true))
  assert_eq(exact.matches("xxz", false), Ok(false))
  let mut deep : CountNode = Repeat(Chain([]), 2147483647, None)
  for _ in 0..<4096 {
    deep = Chain([deep])
  }
  assert_eq(deep.matches("", false), Ok(true))
  assert_eq(deep.matches("x", false), Ok(false))
}

///|
test "counted Python assertions apply at the current scalar offset" {
  let x : CountNode = Ranges([(120, 120)])
  let lf : CountNode = Ranges([(10, 10)])
  let rule : CountNode = Chain([Begin, Repeat(x, 1, Some(65537)), End])
  assert_eq(rule.matches("x\n", true), Ok(true))
  assert_eq(rule.matches("x\n\n", true), Ok(false))
  assert_eq(rule.matches("x\n", false), Ok(false))
  assert_eq(
    CountNode::Chain([x, End, lf, StrictEnd]).matches("x\n", true),
    Ok(true),
  )
  assert_eq(CountNode::Chain([x, StrictEnd]).matches("x\n", true), Ok(false))
  assert_eq(CountNode::Chain([x, Begin]).matches("x", true), Ok(false))
  let context : CountNode = Repeat(Choice([Begin, x]), 70000, Some(70000))
  assert_eq(context.matches("xx", true), Ok(true))
  assert_eq(CountNode::Chain([x, context]).matches("xx", true), Ok(false))
}

///|
test "counted execution limits are distinct from a negative match" {
  let a : CountNode = Ranges([(97, 97)])
  assert_eq(
    a.matches("a".repeat(1048577), false),
    Err("Pattern match exceeded the input limit"),
  )
  let ambiguous : CountNode = Repeat(
    Choice([a, Chain([a, a, a])]),
    65537,
    Some(65537),
  )
  assert_eq(
    ambiguous.matches("a".repeat(65537), false),
    Err("Pattern match exceeded the work limit"),
  )
}

///|
test "field compilation and export preserve counted products and scalar bounds" {
  let nested = "(x{256}){257}"
  let text = "x".repeat(65792)
  assert_eq(portable_pattern(nested), Ok(nested))
  assert_eq(canonical_pattern(nested), Ok(nested))
  for mode in [PatternMode::Xsd, Python] {
    let rule = mode.compile(nested).unwrap()
    assert_eq(rule.matches(text), Ok(true))
    assert_eq(rule.matches(text + "x"), Ok(false))
    let limit = mode.compile("🙂{1,2147483647}").unwrap()
    assert_eq(limit.matches("🙂🙂"), Ok(true))
    assert_eq(limit.matches("🙂X"), Ok(false))
    assert_true(mode.compile("x{2147483648}") is Err(_))
    assert_true(mode.compile("x{70000,69999}") is Err(_))
    assert_true(mode.compile("x{70000})") is Err(_))
  }
  let large = compile_field_pattern("x{2147483647,}").unwrap()
  assert_eq(large.matches("x"), Ok(false))
  let order = compile_field_pattern("[0-9]{1,100000}").unwrap()
  assert_eq(order.matches("1234"), Ok(true))
  assert_eq(order.matches("4\n"), Ok(false))
  assert_eq(order.matches("5".repeat(100001)), Ok(false))
  assert_true(order.matches("5".repeat(1048577)) is Err(_))
}

///|
test "explicit frames cover nested expressions and subtraction without changing the dialect" {
  let open = "(".repeat(4096)
  let close = ")".repeat(4096)
  let source = open + "🙂|B" + close + "z"
  let rule = compile_field_pattern(source).unwrap()
  assert_eq(rule.matches("🙂z"), Ok(true))
  assert_eq(rule.matches("Bz"), Ok(true))
  assert_eq(rule.matches("🙂"), Ok(false))
  assert_eq(portable_pattern(source), Ok(source))
  assert_true(compile_field_pattern("(" + source) is Err(_))
  assert_true(compile_field_pattern(source + ")") is Err(_))
  let diff = "[ab-".repeat(128) + "[a]" + "]".repeat(128)
  let sets = compile_field_pattern(diff).unwrap()
  assert_eq(sets.matches("a"), Ok(true))
  assert_eq(sets.matches("b"), Ok(false))
  assert_true(compile_field_pattern("[ab-" + diff + "d]") is Err(_))
  assert_true(compile_field_pattern("a{0,80000}(?=x)") is Err(_))
}

///|
test "counted Python paths retain final newline and top level alternative rules" {
  for
    (pattern, value, accepted) in [
      ("^x{1,70000}$", "xx\n", true),
      ("x{1,70000}\\Z", "xx\n", false),
      ("A|B{1,70000}", "A\nC", true),
      ("A|B{1,70000}", "Bx", false),
      ("(?:\\A[a-b]{,70000}?)", "ba\n", true),
      ("x{70000}|", "\n", true),
    ] {
    let rule = PatternMode::Python.compile(pattern).unwrap()
    assert_eq(rule.matches(value), Ok(accepted))
  }
  for invalid in ["x{70000}^+", "x{70000}**", "a{70000}\\1", "(a{70000}"] {
    assert_true(PatternMode::Python.compile(invalid) is Err(_))
  }
}

///|
test "default scalar projection of surrogate blocks never admits a surrogate" {
  let policy = FieldPolicy::Frictionless5.default_validation()
  for name in ["HighSurrogates", "LowSurrogates", "HighPrivateUseSurrogates"] {
    let block = "{Is" + name + "}"
    let included = compile_pattern("\\p" + block, policy).unwrap()
    let excluded = compile_pattern("\\P" + block, policy).unwrap()
    assert_eq(included.matches("🙂"), Ok(false))
    assert_eq(excluded.matches("🙂"), Ok(true))
    assert_true(PatternMode::Xsd.compile("\\p" + block) is Err(_))
  }
  assert_true(compile_pattern("\\p{Cs}", policy) is Err(_))
  assert_true(compile_pattern("\\p{IsUnknownExample}", policy) is Err(_))
}
