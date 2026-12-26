///|
test "review needs completed inputs under identical rules, dialect and valid CSV" {
  let schema = "{\"fields\":[{\"name\":\"编号\",\"type\":\"integer\"}]}"
  let a = open_review_csv(schema, "before", "{}")
  let b = open_review_csv(schema, "after", "{}")
  assert_true(push_csv_chunk(a, "编号\nbad\n"))
  assert_true(push_csv_chunk(b, "编号\r\n1\r\nbad"))
  ignore(finish_csv_stream(a))
  assert_true(@json.parse(review_csv_delta(a, b)) is { "complete": false, .. })
  ignore(finish_csv_stream(b))
  let matched = @json.parse(review_csv_delta(a, b))
  assert_true(
    matched
    is {
      "complete": true,
      "introduced": [],
      "absent": [],
      "persistent": [
        { "row": 2, "source": { "startLine": 3, "path": "after", .. }, .. },
      ],
      ..
    },
  )
  for
    (other, dialect, csv) in [
      (schema + " ", "{}", "编号\nbad"),
      (schema, "{ }", "编号\nbad"),
      (schema, "{}", "编号\n\"unterminated"),
    ] {
    let c = open_review_csv(other, "input", dialect)
    ignore(push_csv_chunk(c, csv))
    ignore(finish_csv_stream(c))
    assert_true(
      @json.parse(review_csv_delta(a, c)) is { "complete": false, .. },
    )
  }
  assert_false(push_csv_chunk(b, "appended"))
  assert_true(@json.parse(review_csv_delta(a, b)) is { "complete": false, .. })
}

///|
test "review compares raw cells and counts, not just logical codes or physical lines" {
  let schema = "{\"fields\":[{\"name\":\"id\",\"type\":\"integer\"},{\"name\":\"note\"}]}"
  let dialect = "{\"delimiter\":\"::\",\"lineTerminator\":\"<E>\"}"
  let a = open_review_csv(schema, "a", dialect)
  let b = open_review_csv(schema, "b", dialect)
  for part in ["id:", ":note<E>x::\"行\n2\"<E>y::old<E>"] {
    assert_true(push_csv_chunk(a, part))
  }
  for part in ["id::note<E>y::new<E>x:", ":\"行\n2\"<E>x::\"行\n2\""] {
    assert_true(push_csv_chunk(b, part))
  }
  ignore(finish_csv_stream(a))
  ignore(finish_csv_stream(b))
  let report = @json.parse(review_csv_delta(a, b))
  assert_true(
    report
    is {
      "complete": true,
      "introduced": [{ "row": 1, .. }, { "row": 3, .. }],
      "persistent": [{ "row": 2, .. }],
      "absent": [{ "row": 2, .. }],
      ..
    },
  )
}
