///|
test "impact agrees with separate batch validation at every prefix even after late field errors" {
  let before = parse_table_schema(
    (
      #|{"fields":[{"name":"id","type":"integer"},{"name":"v","type":"integer","constraints":{"minimum":0}}],"primaryKey":"id"}
    ),
  ).unwrap()
  let after = parse_table_schema(
    (
      #|{"fields":[{"name":"id","type":"integer"},{"name":"v","type":"integer","constraints":{"maximum":10}}],"primaryKey":["id","v"]}
    ),
  ).unwrap()
  let header = ["id", "v"]
  for
    sequence in [
      [["01", "1"], ["1", "1"], ["1", "2"], ["2", "12"], ["3", "-2"]],
      [["01", "1"], ["1", "1"], ["1", "2"], ["2", "-2"], ["3", "12"]],
      [["", ""], ["", "", "extra"], ["2", "bad"], ["3", "2"]],
    ] {
    for limit in [0, 1, 10] {
      let impact = SchemaImpact::new(
        "t",
        before,
        after,
        header,
        max_examples=limit,
      ).unwrap()
      let rows = []
      for row in sequence {
        let previous = impact.finish()
        rows.push(row)
        let n = rows.length()
        impact.feed(row, lines=(n + 1, n + 1))
        let result = impact.finish()
        let a = before.validate("t", header, rows).errors.map(e => e.row)
        let b = after.validate("t", header, rows).errors.map(e => e.row)
        let regressions = []
        let recoveries = []
        let mut both = 0
        for i = 1; i <= n; i = i + 1 {
          match (a.contains(i), b.contains(i)) {
            (false, true) => regressions.push(i)
            (true, false) => recoveries.push(i)
            (true, true) => both += 1
            _ => ()
          }
        }
        assert_eq(result.rows, n)
        assert_eq(result.invalid_in_both, both)
        assert_eq(result.newly_invalid, regressions.length())
        assert_eq(result.newly_valid, recoveries.length())
        assert_eq(
          result.accepted_by_both,
          n - both - regressions.length() - recoveries.length(),
        )
        assert_eq(
          result.regressions.map(e => e.diagnostic.row),
          regressions.iter().take(limit).collect(),
        )
        assert_eq(
          result.recoveries.map(e => e.diagnostic.row),
          recoveries.iter().take(limit).collect(),
        )
        assert_eq(previous.rows, n - 1)
      }
    }
  }
}

///|
test "impact rejects foreign keys and incompatible layout before feeding" {
  let base = parse_table_schema(
    (
      #|{"fields":[{"name":"id"}]}
    ),
  ).unwrap()
  let linked = parse_table_schema(
    (
      #|{"fields":[{"name":"id"}],"foreignKeys":[{"fields":"id","reference":{"resource":"","fields":"id"}}]}
    ),
  ).unwrap()
  let renamed = parse_table_schema(
    (
      #|{"fields":[{"name":"new"}]}
    ),
  ).unwrap()
  for
    (right, limit, want) in [
      (linked, 1, "foreign-key-scope"),
      (renamed, 1, "header"),
      (base, -1, "input"),
    ] {
    match SchemaImpact::new("t", base, right, ["id"], max_examples=limit) {
      Ok(_) => fail("invalid setup accepted")
      Err(errors) => assert_eq(errors[0].code, want)
    }
  }
}

///|
test "duplicate examples point to the first physical span for the reported field in both directions" {
  let plain = parse_table_schema(
    (
      #|{"fields":[{"name":"id","type":"integer"},{"name":"ref"}]}
    ),
  ).unwrap()
  let strict = parse_table_schema(
    (
      #|{"fields":[{"name":"id","type":"integer","constraints":{"unique":true}},{"name":"ref","constraints":{"unique":true}}]}
    ),
  ).unwrap()
  for (before, after) in [(plain, strict), (strict, plain)] {
    let comparison = SchemaImpact::new(
      "t",
      before,
      after,
      ["id", "ref"],
      max_examples=3,
    ).unwrap()
    comparison.feed(["01", "a"], lines=(2, 3))
    comparison.feed(["2", "b"], lines=(4, 4))
    comparison.feed(["1", "c"], lines=(5, 5))
    comparison.feed(["1", "b"], lines=(6, 6))
    comparison.feed(["1", "d"], lines=(7, 7))
    comparison.feed(["1", "e"], lines=(8, 8))
    assert_eq(comparison.first_occurrence_lines(1), None)
    assert_eq(comparison.first_occurrence_lines(3), Some((2, 3)))
    assert_eq(comparison.first_occurrence_lines(4), Some((4, 4)))
    assert_eq(comparison.first_occurrence_lines(5), Some((2, 3)))
    assert_eq(comparison.first_occurrence_lines(6), None)
  }
}

///|
test "origins follow key suppression, sample limits and missing line metadata" {
  let plain = parse_table_schema(
    (
      #|{"fields":[{"name":"id","type":"integer"},{"name":"group"}]}
    ),
  ).unwrap()
  let strict = parse_table_schema(
    (
      #|{"fields":[{"name":"id","type":"integer"},{"name":"group"}],"primaryKey":["id","group"]}
    ),
  ).unwrap()
  for limit in [0, 2] {
    let comparison = SchemaImpact::new(
      "t",
      plain,
      strict,
      ["id", "group"],
      max_examples=limit,
    ).unwrap()
    comparison.feed(["01", "a"], lines=(2, 3))
    comparison.feed(["1", "a"], lines=(4, 4))
    assert_eq(
      comparison.first_occurrence_lines(2),
      if limit == 0 {
        None
      } else {
        Some((2, 3))
      },
    )
    comparison.feed(["bad", "x"], lines=(5, 5))
    assert_eq(comparison.first_occurrence_lines(2), None)
    assert_eq(comparison.finish().newly_invalid, 0)
  }
  let mixed = SchemaImpact::new("t", plain, strict, ["id", "group"]).unwrap()
  mixed.feed(["01", "a"])
  mixed.feed(["1", "a"], lines=(4, 4))
  assert_eq(mixed.finish().newly_invalid, 1)
  assert_eq(mixed.first_occurrence_lines(2), None)
}
