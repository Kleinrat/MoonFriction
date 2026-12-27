///|
/// Check the raw spelling before the JavaScript host converts indexes to numbers.
#export_name("is_plan_integer")
pub fn is_plan_integer(text : String) -> Bool {
  @core.parse_control_json(text) is Ok(Number(_, ..))
}

///|
/// Keep the JSON boundary and the embedded index on one numeric contract.
pub fn parse_control_json(text : String) -> Result[Json, String] {
  @core.parse_control_json(text)
}
