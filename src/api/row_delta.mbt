///|
#export_name("reusable_rows")
pub fn reusable_rows(
  old_rows : Int32,
  new_rows : Int32,
  old_checked : Int32,
  new_checked : Int32,
  clean : Bool,
) -> Int32 {
  @core.reusable_rows(old_rows, new_rows, old_checked, new_checked, clean)
}

///|
#export_name("row_change_limit")
pub fn row_change_limit(old_rows : Int32) -> Int32 {
  @core.row_change_limit(old_rows)
}
