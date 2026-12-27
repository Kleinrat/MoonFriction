///|
test "embedded consumer accepts the expected shipment evidence" {
  let report = @embedded_audit.run_conformance()
  assert_eq(report.failures, [])
}

///|
test "a wrong physical line fails only the source check" {
  let report = @embedded_audit.run_conformance(expected_start=4)
  assert_true(report.failures is [message] && message.contains("got 3-4"))
  assert_true(report.source is Null)
  assert_true(report.revision is Object(_) && report.storage is Object(_))
}
