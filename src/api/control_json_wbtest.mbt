///|
test "control indexes validate the decimal before conversion" {
  for
    s in [
      "0", "-0", "0.0", "123e0", "3000e-3", "30.0e-1", "1.5e1", "0e-1000000", "9007199254740991",
    ] {
    assert_true(is_plan_integer(s), msg=s)
  }
  for
    s in [
      "-1", "0.99", "30e-2", "3001e-3", "-1e-1000", "1.00000000000000001", "1e-9999999999999999",
      "9007199254740992", "1e400", "null", "false", "\"1\"", "x",
    ] {
    assert_false(is_plan_integer(s), msg=s)
  }
}

///|
test "trace, control and proof readers reject ambiguous members and limits" {
  let key = "{\"tables\":[],\"t\\u0061bles\":[]}"
  assert_true(trace_csv_json(open_csv_trace(), key).contains("Duplicate key"))
  assert_true(parse_control_json("[".repeat(64) + "]".repeat(64)) is Ok(_))
  assert_true(parse_control_json("[".repeat(65) + "]".repeat(65)) is Err(_))
  assert_true(
    lineage_csv_json(open_csv_trace(), "{\"index\":1e-999}").contains(
      "exact nonnegative",
    ),
  )
  assert_false(verify_shard_proof("{\"index\":1e-999}", "A", "x", "y", x => x))
}
