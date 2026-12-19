///|
#export_name("trace_disk_identity")
pub fn trace_disk_identity(blank : Bool, old : Int32, current : Int32) -> Int32 {
  @core.trace_disk_identity(blank, old, current)
}

///|
#export_name("trace_disk_relation")
pub fn trace_disk_relation(
  old : Int32,
  current : Int32,
  same_reference : Bool,
  old_for_current : Int32,
  target_conflicted : Bool,
) -> Int32 {
  @core.trace_disk_relation(
    old, current, same_reference, old_for_current, target_conflicted,
  )
}

///|
#export_name("lineage_copy_status")
pub fn lineage_copy_status(
  copy : Bool,
  paired : Bool,
  same_before : Bool,
  same_after : Bool,
) -> Int32 {
  @core.lineage_copy_status(copy, paired, same_before, same_after)
}
