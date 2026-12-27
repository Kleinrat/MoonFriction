///|
/// Force a spill after a few keys so test input size is independent of
/// merge width. The duplicate is present in every run. Some runs finish
/// earlier, and a long final key can lower the fan-in after many spills.
async fn check_spilled_keys(count : Int32, wide~ : Bool = false) -> Unit {
  let folder = @fs.tmpdir(prefix="mf-spill")
  defer @fs.remove(folder, recursive=true, allow_missing=true)
  let journal : Journal = {
    writer: RunWriter::open(joined(folder, "findings")),
    max_units: 1048576,
    space: { disk: 0L, peak: 0L, },
    records: 0L,
    full: false,
    overflow: false,
  }
  defer journal.writer.file.close()
  let sort = NativeSort::new(folder, journal.max_units, journal.space, 0)
  let expected = []
  for i in 0..<count {
    let lines = ["共享", "k" + (count - i).to_string()]
    if i % 3 == 0 {
      lines.push("🚊")
      lines.push("\u{e000}")
    }
    if wide && i == count - 1 {
      lines.push("鍵".repeat(RunBlockUnits + 1))
    }
    for line in lines {
      expected.push(line)
      sort.add(line)
    }
    sort.flush(force=true)
  }
  let actual = []
  sort.finish(line => actual.push(line), journal)
  expected.sort_by((a, b) => a.lexical_compare(b))
  assert_eq(actual, expected)
  assert_eq(sort.runs, count)
  assert_eq(journal.space.disk, 0L)
  assert_eq(sort.fan_in, if wide { 8 } else { 32 })
  // A single merge can eliminate at most fan_in - 1 input runs.
  let reduction = sort.fan_in - 1
  assert_eq(sort.merges, (count - 1 + reduction - 1) / reduction)
}

///|
async test "winner tree handles single, partial, full and multiple tiers" {
  for count in [1, 3, 32, 33, 63, 99] {
    check_spilled_keys(count)
  }
  check_spilled_keys(60, wide=true)
}

///|
async test "merge rejects a changed block before exposing any of its keys" {
  let folder = @fs.tmpdir(prefix="mf-bad-block")
  defer @fs.remove(folder, recursive=true, allow_missing=true)
  let sort = NativeSort::new(folder, 1048576, { disk: 0L, peak: 0L, }, 0)
  let run = {
    let writer = sort.writer()
    defer writer.file.close()
    writer.append("a")
    writer.flush()
    writer.append("b")
    let run = writer.finish()
    writer.file.at(run.size - 2L).write(b"c")
    run
  }
  let seen = []
  let message = try {
    sort.merge([run], None, line => seen.push(line), None)
    ""
  } catch {
    Invalid(reason) => reason
    error => raise error
  }
  assert_eq(message, "Corrupt external run block")
  assert_eq(seen, ["a"])
}
