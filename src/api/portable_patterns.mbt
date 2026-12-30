///|
/// Convert one rule, retaining the error so that the package host can
/// attach its original resource and field before staging any files.
#export_name("portable_pattern_json")
pub fn portable_pattern_json(source : String, target : String) -> String {
  let result = match target {
    "canonical" => @core.canonical_pattern(source)
    "portable" => @core.portable_pattern(source)
    "python" => @core.python_export_pattern(source)
    _ => Err("Unknown pattern export target")
  }
  match result {
    Ok(pattern) => ({ "pattern": pattern } : Json).stringify()
    Err(reason) => ({ "error": reason } : Json).stringify()
  }
}
