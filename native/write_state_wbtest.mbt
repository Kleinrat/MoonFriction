///|
/// Small synchronous regression for the state-name writer: the quoted form
/// must equal the standard JSON escaper byte for byte for every code unit
/// class, including the returned code-unit count.
test "write_state_name matches standard JSON escaping" {
  let names = [
    "plain/file.csv", "set-0/0000000000.csv", "分片/样本.bin", "💡", "a\uFEFFb",
    "a\"b.csv", "trailing\"", "a\\b.csv", "trailing\\", "line\nbreak", "tab\there",
    "\u0001ctl", "/slash/", "\u007fdel", "",
  ]
  for name in names {
    let out = StringBuilder()
    let written = write_state_name(out, name)
    let expected = Json::string(name).stringify()
    assert_eq(out.to_string(), expected)
    assert_eq(written, expected.length())
  }
}
