///|
#export_name("shard_leaf")
pub fn shard_leaf(
  path : String,
  digest : String,
  sha256 : (String) -> String,
) -> String {
  @core.shard_leaf(path, digest, sha256).unwrap_or("")
}

///|
#export_name("shard_parent")
pub fn shard_parent(
  level : Int32,
  slot : Int32,
  children : FixedArray[String],
  sha256 : (String) -> String,
) -> String {
  @core.shard_parent(level, slot, children.iter().collect(), sha256).unwrap_or(
    "",
  )
}

///|
#export_name("shard_receipt")
pub fn shard_receipt(
  count : Int32,
  revision : Int32,
  root : String,
  sha256 : (String) -> String,
) -> String {
  @core.shard_receipt(count, revision, root, sha256).unwrap_or("")
}

///|
#export_name("verify_shard_proof")
pub fn verify_shard_proof(
  text : String,
  path : String,
  digest : String,
  expected : String,
  sha256 : (String) -> String,
) -> Bool {
  let json = match parse_control_json(text) {
    Ok(value) => value
    Err(_) => return false
  }
  let proof : @core.ShardProof = @json.from_json(json) catch {
    _ => return false
  }
  proof.verify(path, digest, expected, sha256)
}

///|
#export_name("shard_inventory_root")
pub fn shard_inventory_root(
  names : FixedArray[String],
  digests : FixedArray[String],
  sha256 : (String) -> String,
) -> String {
  @core.shard_inventory_root(
    names.iter().collect(),
    digests.iter().collect(),
    sha256,
  ).unwrap_or("")
}
