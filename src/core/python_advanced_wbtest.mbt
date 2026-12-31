///|
// Expected results use CPython 3.12 re.compile("^" + rule + "$").match.
// Keep the public entry point in these checks, including the fast-path handoff.
fn py_witnesses(cases : Array[(String, String, String)]) -> Unit raise {
  for (rule, yes, no) in cases {
    let compiled = PatternMode::Python.compile(rule).unwrap()
    assert_true(compiled.matches(yes) == Ok(true), msg=rule + " on " + yes)
    assert_true(compiled.matches(no) == Ok(false), msg=rule + " on " + no)
  }
}

///|
test "Python named and numbered captures share participation and undo state" {
  py_witnesses([
    ("(?P<sku>[A-Z]{2})-(?P=sku)\\1", "AB-ABAB", "AB-ABAC"),
    ("(?P<键>.)-(?P=键)", "😀-😀", "😀-甲"),
    ("(?P<a\u{301}>.)(?P=a\u{301})", "甲甲", "甲乙"),
    ("(?P<id>a)?(?P=id)", "aa", ""),
    ("(?P<x>)(?(x)a|b)", "a", "b"),
    ("(?P<x>a)?(?(x)b|c)", "c", "ac"),
    ("(a)?(?(01)b|c)", "ab", "b"),
    ("(a)?(?(1)b)", "", "a"),
    ("(?(1)a|b)(a)", "ba", "aa"),
    ("(?P<x>(?(x)b|a))+", "abb", "aa"),
    ("(?:(?P<x>a)b|a)(?(x)c|d)", "ad", "ac"),
    ("(?=(?P<n>a+))(?P=n)b", "aab", "aba"),
    ("(?P<n>a)|bc", "ax", "bcx"),
    ("(?P<n>.)\\", "a$tail", "a"),
    ("a\\", "a$tail", "a"),
  ])
  let many = "()".repeat(99) + "(?P<n>a)(?(100)(?P=n)|b)\\100"
  py_witnesses([(many, "aa@", "aaa")])
  assert_true(PatternMode::Xsd.compile("(?P<x>a)(?P=x)") is Err(_))
}

///|
test "lookbehind counts scalars, not bytes or UTF-16 units, and sees the whole input" {
  py_witnesses([
    (".(?<=😀|甲)b", "😀b", "ab"),
    (".(?<!😀|甲)b", "ab", "😀b"),
    ("(?<!abc)a", "a", "b"),
    ("(?<=)x", "x", "xx"),
    ("(?<=(?:a?){0})x", "x", "ax"),
    ("..(?<=\\Aab(?=x))x", "abx", "aax"),
    ("..(?<=(?P<tail>.))(?P=tail)", "a😀😀", "a😀a"),
    ("(?P<a>..)..(?<=(?P=a))", "abab", "abba"),
    ("(a)..(?<=\\1b)", "aab", "abb"),
    ("(a)?.(?<=(?(1)b|c))", "c", "ac"),
    ("(?:a(?<=(?P<x>a))z|a)(?(x)x|b)", "ab", "ax"),
    ("a(?<!(?P<x>b))(?(x)x|b)", "ab", "ax"),
    ("a(?<=a$)\\n", "a\n", "a\n\n"),
  ])
  assert_eq(
    PatternMode::Python.compile("(?<=a)b").unwrap().matches("b"),
    Ok(false),
  )
}

///|
test "Python scoped flags inherit, combine, switch character modes and restore" {
  py_witnesses([
    ("(?s:a.b).", "a\nbc", "a\nb\n"),
    ("(?s:a.(?-s:.))", "a\nb", "a\n\n"),
    ("(?m:^a$\\n^b$)", "a\nb\n", "a\nb\nc"),
    ("(?m:a$\\n(?-m:^b)|c)", "c", "a\nb"),
    ("(?m:a$\\n\\Ab|c)", "c", "a\nb"),
    ("(?imsx: ^ a . $ \\n ^ (?-imsx:B ) )", "A\n\nB ", "A\n\nb "),
    ("(?a:\\w(?u:\\w)\\w)\\w", "a中1中", "a中中1"),
    ("(?a:[\\d]\\D[\\s]\\S)", "3３\t\u{A0}", "３3\t\u{A0}"),
    ("(?a:\\w\\b.\\B)", "A甲", "AB"),
    ("(?ai:[a-z]+)", "Kk", "KK"),
    ("(?ai:[^k])", "K", "K"),
    ("(?ai:é)", "é", "É"),
    ("(?ai:K(?u:k)K)", "kKK", "KkK"),
    ("(?P<id>K)(?ai:(?P=id))", "Kk", "KK"),
    ("(?P<id>K)(?i:(?P=id))", "KK", "KA"),
    ("(?i:\\w)", "ι", "\u{345}"),
    ("(?i:[^\\w])", "\u{345}", "ι"),
    ("(?x: a # comment\n + [# ] \\# b )", "aa##b", "aab"),
    ("(?x: a \\  (?-x: ) b )", "a  b", "a b"),
    ("(?x:a # joined\\\nignored\n b)", "ab", "aignoredb"),
    ("a(?# escaped \\) comment)+", "aaa", "a+"),
  ])
}

///|
test "atomic groups commit inner alternatives but keep outer choices and budgets" {
  py_witnesses([
    ("(?>a|ab)c", "ac", "abc"),
    ("(?:a|ab)c", "abc", "ab"),
    ("(?>(?:aa|a){2})", "aa", "a"),
    ("(?>(?P<id>a|aa))(?P=id)", "aa", "aaaa"),
    ("(?:(?>(?P<x>a))z|a)(?(x)x|b)", "ab", "ax"),
    ("(?:(?>(a|ab))b|abb)", "abb", "abx"),
  ])
  let costly = PatternMode::Python.compile("(?<!(?=(a|aa)+z))a+").unwrap()
  assert_eq(costly.matches("a".repeat(38)), Err(PythonExecLimit))
}

///|
test "Python syntax failures include invalid references, widths, names, flags and branches" {
  for
    rule in [
      "(?P<1bad>x)", "(?P<>x)", "(?P<a-b>x)", "(?P<😀>x)", "(?P<\u{1C89}>x)", "(?P<name>x)(?P<name>y)",
      "(?P=missing)", "(?P<open>(?P=open))", "(?(name)a|b)(?P<name>x)", "(?(0)a)",
      "(?(2)a)(x)", "(a)(?(１)b|c)", "(a)(?(1)b|c|d)", "(?(1)a)", "(?(1)a", "(?<=(a)\\1)b",
      "(?<=(a)(?(1)b|c))d", "(?<=(?<=(a))\\1)b", "(?<=a+)b", "(?<!ab|😀)x", "(a+)(?<=\\1)b",
      "(a)(?<=(?(1)a))", "(?P<x>a)(?P<y>(?P=x){4096})(?P<z>(?P=y){4096})(?<=(?P=z){256})",
      "(?au:a)", "(?i-i:a)", "(?-u:a)", "(?a-:a)", "(?L:a)", "(?i)a", "(?x:a # missing newline)",
      "(?x:a * ?)", "(?#bad", "(?>bad",
    ] {
    assert_true(PatternMode::Python.compile(rule) is Err(_), msg=rule)
  }
}
