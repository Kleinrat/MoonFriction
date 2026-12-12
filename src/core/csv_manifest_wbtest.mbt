///|
test "manifest fixture rejects duplicate and empty producer identities" {
  let duplicate = LookupTable::from_csv("source", "id,group\n01,a\n01,b\n").unwrap()
  assert_true(manifest_snapshot(duplicate, ["id"], ["group"], true) is Err(_))
  assert_true(manifest_snapshot(duplicate, ["id"], ["group"], false) is Ok(_))
  let empty = LookupTable::from_csv("source", "id,group\n01,\n").unwrap()
  assert_true(manifest_snapshot(empty, ["id"], ["group"], true) is Err(_))
}

///|
fn test_manifest_record(key : String, line : Int32) -> ManifestRecord {
  {
    key: [key],
    group: ["a"],
    lines: (line, line),
    value_sha256: "ca978112ca1bbdcafac231b39a23dc4da786eff8147c4e72b9807785afee48bb",
  }
}

///|
fn test_manifest_snapshot(records : Array[ManifestRecord]) -> ManifestSnapshot {
  {
    header: ["id", "group", "value"],
    keys: ["id"],
    groups: ["group"],
    value_columns: ["value"],
    row_count: records.length(),
    partitions: manifest_partitions(records.map(row => row.group)),
    records,
  }
}

///|
test "manifest compares ordered identity ranges without data source" {
  let expected = test_manifest_snapshot([
    test_manifest_record("A", 2),
    test_manifest_record("B", 3),
    test_manifest_record("C", 4),
  ])
  let received = test_manifest_snapshot([test_manifest_record("A", 2)])
  let report = verify_csv_manifest(expected, received).unwrap()
  assert_true(!report.is_clean())
  assert_true(report.prefix_truncation_candidate)
  assert_eq(report.missing.map(r => r.key), [["B"], ["C"]])
  assert_eq(report.missing_ranges[0].expected_lines, (3, 4))
  assert_eq(report.missing_ranges[0].previous_received_lines, [(2, 2)])
  assert_eq(report.group_balances[0].missing_count, 2)
  assert_true(
    verify_csv_manifest({ ..expected, row_count: 4, }, received) is Err(_),
  )
}

///|
test "decimal evidence preserves widths and does not depend on CSV order" {
  let runs = manifest_sequences([
    test_manifest_record("010", 2),
    test_manifest_record("10", 3),
    test_manifest_record("009", 4),
    test_manifest_record("012", 5),
    test_manifest_record("08", 6),
    test_manifest_record("009a", 7),
    test_manifest_record("18446744073709551616", 8),
    test_manifest_record("18446744073709551617", 9),
  ])
  assert_eq(runs.length(), 2)
  assert_eq(runs[0].first_key, ["009"])
  assert_eq(runs[0].last_key, ["010"])
  assert_eq(runs[1].count, 2)
}
