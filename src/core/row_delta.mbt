///|
/// Only a closed set of dependent rows may be checked separately. Return the
/// number of previously valid rows whose identity and links can be reused.
/// A negative value rejects inconsistent coverage or a non-unique baseline.
pub fn reusable_rows(
  old_rows : Int32,
  new_rows : Int32,
  old_checked : Int32,
  new_checked : Int32,
  baseline_clean : Bool,
) -> Int32 {
  if !baseline_clean ||
    old_checked < 0 ||
    new_checked < 0 ||
    old_rows < old_checked ||
    new_rows < new_checked {
    return -1
  }
  let retained = old_rows - old_checked
  if retained != new_rows - new_checked {
    return -1
  }
  retained
}

///|
/// Budget for sparse projection updates. A bounded small table may be
/// checked entirely (e.g. the dimension side of a very large fact table).
pub fn row_change_limit(old_rows : Int32) -> Int32 {
  if old_rows < 0 {
    return 0
  }
  if old_rows < 2560 {
    return 256
  }
  if old_rows > 1000000 {
    return 100000
  }
  old_rows / 10
}
