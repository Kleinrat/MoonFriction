///|
/// A caller-chosen stable record identity and a diagnostic from one complete
/// audit. The identity need not be unique. Use the ordered raw cells for strict
/// record comparison, or a separately verified business key when appropriate.
pub(all) struct RecordFinding {
  identity : Array[String]
  diagnostic : Diagnostic
}

///|
/// Indices refer to the caller's input arrays. An unmatched baseline finding
/// can mean that the row disappeared; it is not evidence of a repair.
#derive(Eq, Debug, ToJson)
pub(all) struct DiagnosticDelta {
  introduced : Array[Int32]
  persistent : Array[Int32]
  absent : Array[Int32]
}

///|
/// Match the same resource pair under the same rules. Physical row numbers
/// and filenames may change. Match occurrences, never just distinct codes.
/// Truncated diagnostics are rejected before the first match.
/// This never mutates the caller's input and uses no platform-specific I/O.
pub fn compare_diagnostics(
  before : Array[RecordFinding],
  after : Array[RecordFinding],
  before_total~ : Int64,
  after_total~ : Int64,
) -> Result[DiagnosticDelta, String] {
  guard before_total == before.length().to_int64() &&
    after_total == after.length().to_int64() else {
    return Err("Need complete diagnostics from both inputs")
  }
  fn key(e : RecordFinding) -> (Array[String], String, String, String) {
    let d = e.diagnostic
    (e.identity, d.code, d.field, d.message)
  }
  let pool = Map([])
  let removed = FixedArray::make(before.length(), true)
  for i = before.length() - 1; i >= 0; i = i - 1 {
    let e = before[i]
    pool.get_or_init(key(e), () => []).push(i)
  }
  let persistent = []
  let introduced = []
  for i, e in after {
    if pool.get(key(e)) is Some(candidates) && candidates.pop() is Some(index) {
      removed[index] = false
      persistent.push(i)
    } else {
      introduced.push(i)
    }
  }
  let absent = []
  for i, gone in removed {
    if gone {
      absent.push(i)
    }
  }
  Ok({ introduced, persistent, absent, })
}
