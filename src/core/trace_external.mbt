///|
/// Compact disk-index identity classification. The external store counts
/// physical key occurrences, never chooses a representative of conflicts.
pub fn trace_disk_identity(
  blank : Bool,
  before : Int32,
  after : Int32,
) -> Int32 {
  if blank {
    4
  } else if before > 1 || after > 1 {
    5
  } else if before == 0 {
    1
  } else if after == 0 {
    2
  } else {
    3
  }
}

///|
fn disk_reference(state : Int32) -> ReferenceMatch {
  match state {
    -2 => NoChild
    -1 => BlankReference
    0 => NotFound
    1 => OneTarget((0, 0))
    _ => SeveralTargets
  }
}

///|
/// -2 means absent child, -1 empty reference, otherwise target multiplicity
/// (capped at 2 by the disk index). Low four bits represent the shared reason;
/// bits 4/5/6 are current-match / conflict-excluded / deletion edge.
/// Bit 7 records an unresolved current reference independently of its reason.
pub fn trace_disk_relation(
  old : Int32,
  current : Int32,
  same_reference : Bool,
  old_for_current : Int32,
  target_conflicted : Bool,
) -> Int32 {
  let before = disk_reference(old)
  let after = disk_reference(current)
  let reason = reference_change_reason(
    before,
    after,
    same_reference,
    disk_reference(old_for_current),
  )
  let code = match reason {
    None => 0
    Some("restored") => 1
    Some("source_removed") => 2
    Some("ambiguous_target") => 3
    Some("empty_reference") => 4
    Some("already_missing") => 5
    Some("source_added") => 6
    Some("target_removed") => 7
    Some("reference_changed") => 8
    _ => 15
  }
  let link = if current < 0 {
    0
  } else if target_conflicted {
    32
  } else if current == 1 {
    16
  } else if code == 7 {
    64
  } else {
    0
  }
  code + link + (if current == 0 || current >= 2 { 128 } else { 0 })
}
