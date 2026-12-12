///|
fn writer_test_field(value : Json, key : String) -> Json {
  match value {
    Object(fields) => fields.get(key).unwrap_or(Json::null())
    _ => Json::null()
  }
}

///|
fn writer_test_feed(check : @core.LookupAccumulator) -> @core.LookupReport {
  // The spans correspond to the independently parsed CSV fixtures below.
  for
    (key, start, end) in [
      (["私有,#", "A"], 2, 3),
      (["私有,#", "A"], 4, 4),
      (["私有,#", "A"], 5, 5),
      (["001", "B"], 6, 6),
      ([" 007 ", "西"], 7, 7),
      ([" ", ""], 8, 8),
    ] {
    check.feed(key, master=true, start_line=start, end_line=end).unwrap()
  }
  for
    (key, start, end) in [
      (["私有,#", "A"], 2, 3),
      (["私有,#", "A"], 4, 4),
      (["001", "B"], 5, 5),
      (["1", "B"], 6, 6),
      (["missing\"value", "A"], 7, 7),
      (["", "A"], 8, 8),
    ] {
    check.feed(key, master=false, start_line=start, end_line=end).unwrap()
  }
  check.finish().unwrap()
}

///|
test "projected export streams match batch bytes for all finding groups" {
  let master = @core.LookupTable::from_csv(
    "master", "id,site,note\r\n\"私有,#\",A,\"private-note\r\ncontinued\"\r\n\"私有,#\",A,later\r\n\"私有,#\",A,third\r\n001,B,good\r\n 007 ,西,unused\r\n ,,blank",
  ).unwrap()
  let detail = @core.LookupTable::from_csv(
    "detail", "zone,ref,note\nA,\"私有,#\",\"secret\ncontinued\"\nA,\"私有,#\",again\nB,001,matched\nB,1,missing\nA,\"missing\"\"value\",extra\nA,\"\",blank",
  ).unwrap()
  for trim in [false, true] {
    let baseline = @core.reconcile_tables(
      master,
      ["id", "site"],
      detail,
      ["ref", "zone"],
      max_examples=0,
      trim_keys=trim,
    ).unwrap()
    let (expected_csv, csv_clean) = @core.reconcile_issue_csv(
      master,
      ["id", "site"],
      detail,
      ["ref", "zone"],
      trim_keys=trim,
    ).unwrap()
    let csv_chunks : Array[String] = []
    let csv = @core.LookupAccumulator::csv_writer(
      2,
      chunk => csv_chunks.push(chunk),
      trim_keys=trim,
    ).unwrap()
    assert_eq(csv_chunks.length(), 1)
    assert_true(csv_chunks[0].has_prefix("\uFEFF"))
    let csv_report = writer_test_feed(csv)
    assert_eq(csv_report, baseline)
    assert_eq(csv_report.is_clean(), csv_clean)
    assert_false(csv_clean)
    assert_eq(csv_report.matched, 1)
    assert_eq(csv_report.missing_reference.count, 2)
    assert_eq(csv_report.ambiguous_reference.count, 2)
    assert_eq(csv_report.empty_reference.count, 1)
    assert_eq(csv_report.duplicate_master.count, 2)
    assert_eq(csv_report.empty_master.count, 1)
    assert_eq(csv_report.unused_master_keys.count, 1)
    for
      group in [
        csv_report.missing_reference,
        csv_report.ambiguous_reference,
        csv_report.empty_reference,
        csv_report.duplicate_master,
        csv_report.empty_master,
        csv_report.unused_master_keys,
      ] {
      assert_true(group.examples.is_empty())
    }
    assert_eq(csv_chunks.length(), 10)
    assert_true(csv_chunks[1].contains("台账重复登记,台账,4,4,"))
    assert_true(csv_chunks[1].contains("第 2–3 行"))
    assert_true(
      csv_chunks[4].contains("明细对应多条台账记录,明细,2,3,"),
    )
    assert_true(csv_chunks[4].contains("第 2–3、4 行"))
    assert_true(
      csv_chunks[9].contains("尚无明细引用的台账编号,台账,7,7,"),
    )
    assert_true(csv_chunks[9].contains(" 007 "))
    assert_eq(csv_chunks.join(""), expected_csv)
    assert_eq(csv.finish().unwrap(), csv_report)
    assert_true(
      csv.feed(["001", "B"], master=false, start_line=9, end_line=9) is Err(_),
    )
    assert_eq(csv_chunks.join(""), expected_csv)

    let expected_chunks : Array[String] = []
    let expected_clean = @core.write_reconcile_issue_sarif(
      master,
      ["id", "site"],
      detail,
      ["ref", "zone"],
      chunk => expected_chunks.push(chunk),
      master_uri="data/%23master.csv",
      detail_uri="file:///detail.csv",
      trim_keys=trim,
    ).unwrap()
    let (batch_log, batch_clean) = @core.reconcile_issue_sarif(
      master,
      ["id", "site"],
      detail,
      ["ref", "zone"],
      master_uri="data/%23master.csv",
      detail_uri="file:///detail.csv",
      trim_keys=trim,
    ).unwrap()
    let sarif_chunks : Array[String] = []
    let sarif = @core.LookupAccumulator::sarif_writer(
      2,
      chunk => sarif_chunks.push(chunk),
      master_uri="data/%23master.csv",
      detail_uri="file:///detail.csv",
      trim_keys=trim,
    ).unwrap()
    assert_eq(sarif_chunks.length(), 1)
    let sarif_report = writer_test_feed(sarif)
    assert_eq(sarif_report, baseline)
    assert_eq(sarif_report.is_clean(), expected_clean)
    assert_eq(expected_clean, batch_clean)
    assert_eq(sarif_chunks.length(), 11)
    let text = sarif_chunks.join("")
    assert_eq(text, expected_chunks.join(""))
    let log = @json.parse(text)
    assert_eq(log, batch_log)
    assert_false(text.contains("私有"))
    assert_false(text.contains("private-note"))
    assert_false(text.contains("missing\\\"value"))
    guard writer_test_field(log, "runs") is Array([run]) &&
      writer_test_field(run, "results") is Array(results) else {
      fail("Missing SARIF result array")
    }
    assert_eq(results.length(), 9)
    let first = results[3]
    let second = results[4]
    assert_eq(
      writer_test_field(first, "ruleId"),
      Json::string("reconcile.ambiguous_reference"),
    )
    assert_eq(
      writer_test_field(second, "ruleId"),
      Json::string("reconcile.ambiguous_reference"),
    )
    let expected_related : Json = [
      {
        "id": 1,
        "message": { "text": "First master record" },
        "physicalLocation": {
          "artifactLocation": {
            "uri": "data/%23master.csv",
            "uriBaseId": "%SRCROOT%",
          },
          "region": { "startLine": 2, "endLine": 3 },
        },
      },
      {
        "id": 2,
        "message": { "text": "Second master record" },
        "physicalLocation": {
          "artifactLocation": {
            "uri": "data/%23master.csv",
            "uriBaseId": "%SRCROOT%",
          },
          "region": { "startLine": 4, "endLine": 4 },
        },
      },
    ]
    assert_eq(writer_test_field(first, "relatedLocations"), expected_related)
    assert_eq(writer_test_field(second, "relatedLocations"), expected_related)
    assert_eq(
      writer_test_field(first, "locations"),
      (
        [
          {
            "physicalLocation": {
              "artifactLocation": { "uri": "file:///detail.csv" },
              "region": { "startLine": 2, "endLine": 3 },
            },
          },
        ] : Json),
    )
    assert_eq(sarif.finish().unwrap(), sarif_report)
    assert_true(
      sarif.feed(["001", "B"], master=false, start_line=9, end_line=9) is Err(_),
    )
    assert_eq(sarif_chunks.join(""), text)
  }
}

///|
test "empty projected exports complete once and reject new feeds" {
  let csv_chunks : Array[String] = []
  let csv = @core.LookupAccumulator::csv_writer(1, chunk => {
    csv_chunks.push(chunk)
  }).unwrap()
  let sarif_chunks : Array[String] = []
  let sarif = @core.LookupAccumulator::sarif_writer(
    1,
    chunk => sarif_chunks.push(chunk),
    master_uri="master.csv",
    detail_uri="detail.csv",
  ).unwrap()
  assert_true(csv.finish().unwrap().is_clean())
  assert_true(sarif.finish().unwrap().is_clean())
  assert_eq(csv_chunks.length(), 1)
  assert_eq(sarif_chunks.length(), 2)
  guard writer_test_field(@json.parse(sarif_chunks.join("")), "runs")
    is Array([run]) else {
    fail("Expected a complete SARIF document")
  }
  assert_eq(writer_test_field(run, "results"), Json::array([]))
  assert_true(csv.finish().unwrap().is_clean())
  assert_true(sarif.finish().unwrap().is_clean())
  assert_eq(csv_chunks.length(), 1)
  assert_eq(sarif_chunks.length(), 2)
}

///|
test "projected export constructor errors emit nothing and late feed errors poison finish" {
  let chunks : Array[String] = []
  let sink = chunk => chunks.push(chunk)
  assert_true(@core.LookupAccumulator::csv_writer(0, sink) is Err(_))
  assert_true(
    @core.LookupAccumulator::sarif_writer(
      0,
      sink,
      master_uri="master.csv",
      detail_uri="detail.csv",
    )
    is Err(_),
  )
  for
    (master, detail) in [
      ("bad space.csv", "detail.csv"),
      ("master.csv", "bad%2.csv"),
    ] {
    assert_true(
      @core.LookupAccumulator::sarif_writer(
        1,
        sink,
        master_uri=master,
        detail_uri=detail,
      )
      is Err(_),
    )
  }
  assert_true(chunks.is_empty())
  for
    writer in [
      @core.LookupAccumulator::csv_writer(1, sink).unwrap(),
      @core.LookupAccumulator::sarif_writer(
        1,
        sink,
        master_uri="master.csv",
        detail_uri="detail.csv",
      ).unwrap(),
    ] {
    writer.feed(["unused"], master=true, start_line=2, end_line=2).unwrap()
    writer.feed(["missing"], master=false, start_line=2, end_line=2).unwrap()
    let count = chunks.length()
    assert_true(
      writer.feed([], master=false, start_line=3, end_line=3) is Err(_),
    )
    assert_true(
      writer.feed(["missing"], master=false, start_line=3, end_line=3) is Err(_),
    )
    assert_true(writer.finish() is Err(_))
    assert_true(writer.finish() is Err(_))
    // No unused-key results or SARIF footer may follow the invalid row.
    // The caller must discard the already-emitted prefix on failure.
    assert_eq(chunks.length(), count)
  }
}

///|
test "trimmed match and unused-key notes can still produce a clean verdict" {
  for sarif in [false, true] {
    for trim in [false, true] {
      let chunks : Array[String] = []
      let sink = chunk => chunks.push(chunk)
      let check = if sarif {
        @core.LookupAccumulator::sarif_writer(
          1,
          sink,
          master_uri="master.csv",
          detail_uri="detail.csv",
          trim_keys=trim,
        ).unwrap()
      } else {
        @core.LookupAccumulator::csv_writer(1, sink, trim_keys=trim).unwrap()
      }
      check.feed([" 001 "], master=true, start_line=2, end_line=2).unwrap()
      check.feed(["007"], master=true, start_line=3, end_line=3).unwrap()
      check.feed(["001"], master=false, start_line=2, end_line=2).unwrap()
      let report = check.finish().unwrap()
      assert_eq(report.matched, if trim { 1 } else { 0 })
      assert_eq(report.missing_reference.count, if trim { 0 } else { 1 })
      assert_eq(report.unused_master_keys.count, if trim { 1 } else { 2 })
      assert_eq(report.is_clean(), trim)
      if sarif && trim {
        guard writer_test_field(@json.parse(chunks.join("")), "runs")
          is Array([run]) &&
          writer_test_field(run, "results") is Array([note]) else {
          fail("Expected a new log containing one unused-key note")
        }
        assert_eq(writer_test_field(note, "level"), Json::string("note"))
        assert_eq(
          writer_test_field(note, "ruleId"),
          Json::string("reconcile.unused_master_keys"),
        )
      }
      assert_eq(
        chunks.length(),
        (if sarif { 2 } else { 1 }) + (if trim { 1 } else { 3 }),
      )
    }
  }
}
