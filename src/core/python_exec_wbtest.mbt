///|
fn py_test_char(c : Char) -> PyNode {
  Chars([(c.to_int(), c.to_int())])
}

///|
test "Python assertions are scalar boundaries and $ permits exactly one final LF" {
  let end = PyNode::Seq([
    Assert(BeginAnchor(false)),
    Assert(BeginAnchor(false)),
    Assert(End(false)),
  ])
  assert_eq(end.matches("", 0), Ok(true))
  assert_eq(end.matches("\n", 0), Ok(true))
  assert_eq(end.matches("\n\n", 0), Ok(false))
  assert_eq(PyNode::Assert(StrictEnd).matches("\n", 0), Ok(false))
  assert_eq(PyNode::Assert(Boundary(false, false)).matches("", 0), Ok(false))
  assert_eq(PyNode::Assert(Boundary(true, false)).matches("", 0), Ok(false))
  let any = PyNode::Chars(unicode_scalar_ranges)
  let pair = PyNode::Seq([
    Assert(Boundary(true, false)),
    any,
    Assert(Boundary(false, false)),
    any,
    Assert(Boundary(true, false)),
    Assert(StrictEnd),
  ])
  assert_eq(pair.matches("𐐀_", 0), Ok(true))
  assert_eq(pair.matches("😄_", 0), Ok(false))
  assert_eq(pair.matches("a\u{301}", 0), Ok(false))
  assert_eq(PyNode::Assert(Boundary(false, false)).matches("!", 0), Ok(true))
}

///|
test "Python captures restore previous contents on branch and repeat failure" {
  let a = py_test_char('a')
  let b = py_test_char('b')
  let ab = PyNode::Seq([a, b])
  let ref1 = PyNode::Ref(1, Exact)
  // (?:(a)|ab)\1 cannot use the capture from a failed first branch.
  let branch = PyNode::Alt([Group(1, a), ab])
  assert_eq(
    PyNode::Seq([branch, ref1, Assert(StrictEnd)]).matches("aba", 1),
    Ok(false),
  )
  // (?:(a)|b)+\1 uses the last participating capture, even when a later
  // iteration takes another branch and the tail must backtrack.
  let run = PyNode::Repeat(Alt([Group(1, a), b]), 1, None, 'g')
  let repeated = PyNode::Seq([run, ref1, Assert(StrictEnd)])
  assert_eq(repeated.matches("aba", 1), Ok(true))
  assert_eq(repeated.matches("bba", 1), Ok(false))
  let capture = PyNode::Group(1, Repeat(a, 1, None, 'g'))
  let doubled = PyNode::Seq([capture, ref1, Assert(StrictEnd)])
  assert_eq(doubled.matches("aaaa", 1), Ok(true))
  assert_eq(doubled.matches("aaa", 1), Ok(false))
  assert_eq(PyNode::Seq([Group(1, Seq([])), ref1]).matches("", 1), Ok(true))
}

///|
test "Python scoped ignore case references compare simple lowercase spellings" {
  let scalar = PyNode::Group(1, Chars(unicode_scalar_ranges))
  let folded = PyNode::Seq([scalar, Ref(1, Unicode), Assert(StrictEnd)])
  let exact = PyNode::Seq([scalar, Ref(1, Exact), Assert(StrictEnd)])
  for pair in ["𐐀𐐨", "İi", "KK", "ßẞ", "ΩΩ", "Σσ"] {
    assert_eq(folded.matches(pair, 1), Ok(true))
    assert_eq(exact.matches(pair, 1), Ok(false))
  }
  for pair in ["ıi", "Σς", "sſ", "µΜ", "ﬅﬆ", "AAa"] {
    assert_eq(folded.matches(pair, 1), Ok(false))
  }
  assert_eq(folded.matches("ıı", 1), Ok(true))
  assert_eq(exact.matches("📙📙", 1), Ok(true))
}

///|
test "Python lookahead is atomic and only positive success exports captures" {
  let a = py_test_char('a')
  let b = py_test_char('b')
  let ref1 = PyNode::Ref(1, Exact)
  let long = PyNode::Look(true, 0, Group(1, Repeat(a, 1, None, 'g')))
  let short = PyNode::Look(true, 0, Group(1, Repeat(a, 1, None, 'l')))
  assert_eq(
    PyNode::Seq([long, ref1, a, Assert(StrictEnd)]).matches("aa", 1),
    Ok(false),
  )
  assert_eq(
    PyNode::Seq([short, ref1, a, Assert(StrictEnd)]).matches("aa", 1),
    Ok(true),
  )
  let negative = PyNode::Look(false, 0, Seq([Group(1, a), b]))
  assert_eq(PyNode::Seq([negative, a]).matches("a", 1), Ok(true))
  assert_eq(PyNode::Seq([negative, ref1]).matches("a", 1), Ok(false))
  assert_eq(PyNode::Seq([negative, a]).matches("ab", 1), Ok(false))
  let nested = PyNode::Look(false, 0, Look(false, 0, a))
  assert_eq(nested.matches("a", 0), Ok(true))
  assert_eq(nested.matches("b", 0), Ok(false))
}

///|
test "Python possessive repeats commit each successful iteration" {
  let a = py_test_char('a')
  let branch = PyNode::Alt([Seq([a, a]), a])
  for mode in ['g', 'l', 'p'] {
    let exact = PyNode::Repeat(branch, 2, Some(2), mode)
    assert_eq(exact.matches("aa", 0), Ok(mode != 'p'))
    let star = PyNode::Repeat(a, 0, None, mode)
    assert_eq(
      PyNode::Seq([star, a, Assert(StrictEnd)]).matches("aaa", 0),
      Ok(mode != 'p'),
    )
    let empty = PyNode::Repeat(Group(1, Seq([])), 3, None, mode)
    assert_eq(PyNode::Seq([empty, Ref(1, Exact), a]).matches("a", 1), Ok(true))
  }
  let optional = PyNode::Repeat(Alt([Seq([]), a]), 0, None, 'g')
  assert_eq(
    PyNode::Seq([optional, Assert(StrictEnd)]).matches("a", 0),
    Ok(true),
  )
}

///|
test "Python scalar runs share one fallback and budget failures remain errors" {
  let a = py_test_char('a')
  let text = "a".repeat(80000)
  let long = PyNode::Seq([Repeat(a, 1, None, 'g'), a, Assert(StrictEnd)])
  assert_eq(long.matches(text, 0), Ok(true))
  let branch = PyNode::Alt([a, Seq([a, a])])
  let expensive = PyNode::Seq([Repeat(branch, 0, None, 'g'), py_test_char('b')])
  let negative = PyNode::Look(false, 0, expensive)
  assert_eq(negative.matches("a".repeat(30), 0), Err(PythonExecLimit))
  assert_eq(
    PyNode::Ref(1, Exact).matches("", 0),
    Err("Invalid Python capture index"),
  )
}
