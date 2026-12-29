///|
fn output_fixture(n : Int32) -> @core.CsvVersionDiff {
  let a = StringBuilder()
  let b = StringBuilder()
  a.write_string("site,id,v,left\r\n")
  b.write_string("id,site,right,v\r\n")
  for i in 0..<n {
    a.write_string(
      "西,g\{i},\"去,掉\",z\r\n西,k\{i},a,b\r\n西,dup,v,z\r\n",
    )
    b.write_string(
      "a\{i},西,x,\"多\r\n行\"\r\nk\{i},西,y,\"😀\"\"\\\"\r\n",
    )
  }
  let old = @core.LookupTable::from_csv("a", a.to_string()).unwrap()
  let new = @core.LookupTable::from_csv("b", b.to_string()).unwrap()
  @core.compare_csv_versions(old, new, ["site", "id"]).unwrap()
}

///|
async test "diff output matches derived JSON at both row and span boundaries" {
  for n in [0, 1, 127, 128, 129, 256, 257] {
    let report = output_fixture(n)
    let out = StringBuilder()
    let mut count = 0
    write_diff(report, chunk => {
      count += 1
      out.write_view(chunk)
    })
    let expected : Json = {
      "ok": report.is_clean(),
      "complete": true,
      "report": @json.to_json(report),
    }
    assert_eq(out.to_string(), expected.stringify() + "\n")
    if n == 257 {
      assert_true(count > 1)
      assert_eq(report.conflicts[0].old_lines.length(), n)
      assert_eq(report.conflicts[0].new_lines.length(), 0)
    }
  }
}

///|
async test "diff writer propagates a failed write without appending a trailer" {
  let mut count = 0
  let message = try {
    write_diff(output_fixture(512), _ => {
      count += 1
      if count == 2 {
        raise Invalid("broken writer")
      }
    })
    ""
  } catch {
    Invalid(reason) => reason
    error => raise error
  }
  assert_eq(message, "broken writer")
  assert_eq(count, 2)
}

///|
async test "diff alternates compact and split conflicts with escaped keys" {
  let a = StringBuilder()
  let b = StringBuilder()
  a.write_string("id,x\n")
  b.write_string("id,x\n")
  for
    i, pair in [
      (2, 2),
      (64, 64),
      (64, 65),
      (1, 2),
      (129, 129),
      (0, 130),
      (1, 2),
    ] {
    let (left, right) = pair
    let entry = "\"\{i}中\"\"😀\r\n键\",ok\n"
    for _ in 0..<left {
      a.write_string(entry)
    }
    for _ in 0..<right {
      b.write_string(entry)
    }
  }
  let old = @core.LookupTable::from_csv("a", a.to_string()).unwrap()
  let new = @core.LookupTable::from_csv("b", b.to_string()).unwrap()
  let report = @core.compare_csv_versions(old, new, ["id"]).unwrap()
  assert_eq(report.conflicts.length(), 7)
  let out = StringBuilder()
  write_diff(report, chunk => out.write_view(chunk))
  let expected : Json = {
    "ok": false,
    "complete": true,
    "report": @json.to_json(report),
  }
  assert_eq(out.to_string(), expected.stringify() + "\n")
}
