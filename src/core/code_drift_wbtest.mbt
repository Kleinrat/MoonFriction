///|
test "a changed code distinguishes expected owners, absence and unknown references" {
  let audit = CodeAudit::new(max_examples=2).unwrap()
  audit.assign("IST", "1701", after=false, start_line=2, end_line=3).unwrap()
  audit.assign("ISL", "13696", after=false, start_line=4, end_line=4).unwrap()
  audit.assign("ISL", "1701", after=true, start_line=2, end_line=2).unwrap()
  audit.assign("IST", "13696", after=true, start_line=3, end_line=3).unwrap()
  for i, value in ["1701", "13696", "123", ""] {
    audit
    .reference("IST", value, start_line=i * 2 + 2, end_line=i * 2 + 3)
    .unwrap()
  }
  audit.reference("missing", "1701", start_line=10, end_line=10).unwrap()
  let report = audit.finish().unwrap()
  assert_false(report.is_clean())
  assert_eq(report.unresolved, 1)
  assert_eq(report.changed_references, 4)
  let first = report.changes[0]
  assert_eq(first.code, "IST")
  assert_eq(first.before_lines, (2, 3))
  assert_eq(first.after_lines, (3, 3))
  assert_eq(
    (first.previous, first.current, first.other, first.unknown),
    (1, 1, 1, 1),
  )
  assert_eq(first.examples.length(), 2)
  assert_eq(first.examples[1].lines, (4, 5))
  assert_eq(report.changes[1].references, 0)
  assert_eq(audit.finish().unwrap(), report)
  assert_true(audit.reference("IST", "", start_line=1, end_line=1) is Err(_))
}

///|
test "code audit preserves exact keys across pages and changes without samples" {
  let audit = CodeAudit::new(max_examples=0).unwrap()
  for i in 0..<9000 {
    audit
    .assign(
      "站😀" + i.to_string(),
      "a",
      after=false,
      start_line=i + 2,
      end_line=i + 2,
    )
    .unwrap()
  }
  for j in 0..<9000 {
    let i = 8999 - j
    audit
    .assign(
      "站😀" + i.to_string(),
      if i % 500 == 0 {
        "b"
      } else {
        "a"
      },
      after=true,
      start_line=j + 2,
      end_line=j + 2,
    )
    .unwrap()
  }
  for i in 0..<9000 {
    audit
    .reference("站😀" + i.to_string(), "a", start_line=i + 2, end_line=i + 2)
    .unwrap()
  }
  let result = audit.finish().unwrap()
  assert_eq(result.stable, 8982)
  assert_eq(result.changes.length(), 18)
  assert_eq(result.changes[17].code, "站😀8500")
  assert_eq(result.changes[17].examples.length(), 0)
  assert_eq(result.changes[17].previous, 1)
}

///|
test "a malformed or out of order dictionary cannot yield a partial audit" {
  assert_true(CodeAudit::new(max_examples=-1) is Err(_))
  for after in [true, false] {
    let audit = CodeAudit::new().unwrap()
    audit.assign("a", "1", after~, start_line=2, end_line=2).unwrap()
    assert_true(
      audit.assign("a", "1", after~, start_line=3, end_line=3) is Err(_),
    )
    assert_true(audit.finish() is Err(_))
  }
  let audit = CodeAudit::new().unwrap()
  audit.reference("new", "0", start_line=1, end_line=1).unwrap()
  assert_true(
    audit.assign("a", "1", after=true, start_line=2, end_line=2) is Err(_),
  )
  assert_true(audit.finish() is Err(_))
}
