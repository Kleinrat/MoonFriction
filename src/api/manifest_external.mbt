///|
#export_name("new_manifest_external_projection")
pub fn new_manifest_external_projection(
  header : FixedArray[String],
  keys : FixedArray[String],
  groups : FixedArray[String],
) -> @core.ManifestExternalProjection {
  @core.ManifestExternalProjection::new(
    header.iter().collect(),
    keys.iter().collect(),
    groups.iter().collect(),
  )
}

///|
#export_name("manifest_external_projection_error")
pub fn manifest_external_projection_error(
  projection : @core.ManifestExternalProjection,
) -> String {
  projection.error
}

///|
#export_name("manifest_external_value_columns")
pub fn manifest_external_value_columns(
  projection : @core.ManifestExternalProjection,
) -> FixedArray[String] {
  FixedArray::from_array(projection.value_columns)
}

///|
#export_name("project_manifest_external_row")
pub fn project_manifest_external_row(
  projection : @core.ManifestExternalProjection,
  cells : FixedArray[String],
  producer : Bool,
  write : (FixedArray[String], FixedArray[String], FixedArray[String], Bool) -> Unit,
) -> Bool {
  projection.project(cells.iter().collect(), producer, (a, b, c, d) => {
    write(
      FixedArray::from_array(a),
      FixedArray::from_array(b),
      FixedArray::from_array(c),
      d,
    )
  })
}

///|
#export_name("validate_manifest_external_record")
pub fn validate_manifest_external_record(
  projection : @core.ManifestExternalProjection,
  key : FixedArray[String],
  group : FixedArray[String],
  hash : String,
) -> Bool {
  projection.valid_record(key.iter().collect(), group.iter().collect(), hash)
}

///|
#export_name("classify_manifest_external")
pub fn classify_manifest_external(
  expected : Bool,
  received : Int32,
  blank : Bool,
  before_group : String,
  after_group : String,
  before_hash : String,
  after_hash : String,
  comparable : Bool,
) -> Int32 {
  @core.manifest_external_category(
    expected, received, blank, before_group, after_group, before_hash, after_hash,
    comparable,
  )
}

///|
#export_name("manifest_external_next_number")
pub fn manifest_external_next_number(a : String, b : String) -> Bool {
  @core.manifest_external_next_number(a, b)
}
