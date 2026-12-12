///|
/// Reuse v1 column selection rules for a streaming projection.
pub(all) struct ManifestExternalProjection {
  key_positions : Array[Int32]
  group_positions : Array[Int32]
  value_positions : Array[Int32]
  value_columns : Array[String]
  key_group_overlap : Array[(Int32, Int32)]
  width : Int32
  error : String
}

///|
pub fn ManifestExternalProjection::new(
  header : Array[String],
  keys : Array[String],
  groups : Array[String],
) -> ManifestExternalProjection {
  let key_positions = []
  let group_positions = []
  let value_positions = []
  let key_group_overlap = []
  let value_columns = header.filter(c => {
    !keys.contains(c) && !groups.contains(c)
  })
  value_columns.sort_by((a, b) => a.lexical_compare(b))
  let mut error = ""
  if header.is_empty() ||
    keys.is_empty() ||
    groups.is_empty() ||
    !unique_manifest_columns(header) ||
    !unique_manifest_columns(keys) ||
    !unique_manifest_columns(groups) ||
    !keys.iter().all(c => header.contains(c)) ||
    !groups.iter().all(c => header.contains(c)) {
    error = "Invalid manifest column selection"
  } else {
    for c in keys {
      key_positions.push(header.search(c).unwrap())
    }
    for c in groups {
      group_positions.push(header.search(c).unwrap())
    }
    for c in value_columns {
      value_positions.push(header.search(c).unwrap())
    }
    for i, c in keys {
      if groups.search(c) is Some(j) {
        key_group_overlap.push((i, j))
      }
    }
  }
  {
    key_positions,
    group_positions,
    value_positions,
    value_columns,
    key_group_overlap,
    width: header.length(),
    error,
  }
}

///|
pub fn ManifestExternalProjection::project(
  self : ManifestExternalProjection,
  cells : Array[String],
  producer : Bool,
  write : (Array[String], Array[String], Array[String], Bool) -> Unit,
) -> Bool {
  if !self.error.is_empty() || cells.length() != self.width {
    return false
  }
  let key = self.key_positions.map(i => cells[i])
  let group = self.group_positions.map(i => cells[i])
  let blank = key.contains("")
  if producer && (blank || group.contains("")) {
    return false
  }
  write(key, group, self.value_positions.map(i => cells[i]), blank)
  true
}

///|
pub fn ManifestExternalProjection::valid_record(
  self : ManifestExternalProjection,
  key : Array[String],
  group : Array[String],
  hash : String,
) -> Bool {
  self.error.is_empty() &&
  key.length() == self.key_positions.length() &&
  group.length() == self.group_positions.length() &&
  !key.contains("") &&
  !group.contains("") &&
  valid_manifest_digest(hash) &&
  self.key_group_overlap.iter().all(pair => key[pair.0] == group[pair.1])
}

///|
/// A compact classification flags word used by the host disk merge.
/// Categories are mutually exclusive except moved and changed values.
pub fn manifest_external_category(
  expected : Bool,
  received : Int32,
  blank : Bool,
  before_group : String,
  after_group : String,
  before_hash : String,
  after_hash : String,
  comparable : Bool,
) -> Int32 {
  if blank || received > 1 {
    16
  } else if received == 0 {
    1
  } else if !expected {
    2
  } else {
    (if before_group != after_group { 4 } else { 0 }) +
    (if comparable && before_hash != after_hash { 8 } else { 0 })
  }
}

///|
pub fn manifest_external_next_number(a : String, b : String) -> Bool {
  !a.is_empty() &&
  a.length() == b.length() &&
  a.iter().all(c => c >= '0' && c <= '9') &&
  b.iter().all(c => c >= '0' && c <= '9') &&
  next_decimal_token(a, b)
}
