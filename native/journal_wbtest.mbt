///|
/// Simulate a same-length overwrite before the staged report is committed.
/// A length check passes but the delivered bytes differ from the findings.
async test "diagnostic journal verifies the staged bytes before installing" {
  let folder = @fs.tmpdir(prefix="mf-journal")
  defer @fs.remove(folder, recursive=true, allow_missing=true)
  let report = joined(folder, "results.jsonl")
  let message = try {
    install_diagnostics(report, out => {
      out.write(b"{\"row\":1}\n")
      out.file.at(7L).write(b"2")
    })
    ""
  } catch {
    Invalid(reason) => reason
    error => raise error
  }
  assert_eq(message, "Incomplete or changed JSON Lines file")
  assert_false(@fs.exists(report))
  install_diagnostics(report, out => out.write(b"{\"row\":1}\n"))
  assert_eq(@fs.read_text(report), "{\"row\":1}\n")
}
