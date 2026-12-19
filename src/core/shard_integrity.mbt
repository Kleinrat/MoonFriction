///|
/// MFD1 commits to relative path bytes as well as content. The host supplies
/// SHA-256 over UTF-8, returning lowercase hex, and checks filesystem aliases.
pub fn shard_leaf(
  path : String,
  digest : String,
  sha256 : (String) -> String,
) -> String? {
  if !valid_manifest_digest(digest) ||
    !safe_resource_path(path) ||
    path.split("/").any(part => part == "" || part == ".") {
    return None
  }
  Some(sha256("mfd1/leaf/\{digest}/\{path}"))
}

///|
/// Nodes are ordered, never padded. The final group can have a single child.
/// Levels are one-based and slots are zero-based within a level.
pub fn shard_parent(
  level : Int32,
  slot : Int32,
  children : Array[String],
  sha256 : (String) -> String,
) -> String? {
  if level < 1 ||
    level > 8 ||
    slot < 0 ||
    children.is_empty() ||
    children.length() > 16 ||
    !children.iter().all(valid_manifest_digest) {
    return None
  }
  Some(sha256("mfd1/node/\{level}/\{slot}/" + children.join("")))
}

///|
/// Content roots are stable across fresh builds. The receipt also commits
/// to the file count and revision so reverting bytes cannot replay an update.
pub fn shard_receipt(
  count : Int32,
  revision : Int32,
  root : String,
  sha256 : (String) -> String,
) -> String? {
  if count <= 0 || revision <= 0 || !valid_manifest_digest(root) {
    return None
  }
  Some(sha256("mfd1/receipt/\{count}/\{revision}/\{root}"))
}

///|
/// The path, its actual file hash and a trusted receipt are independent
/// verifier inputs. Sibling lists omit the current node and run bottom-up.
#derive(ToJson, @json.FromJson)
pub(all) struct ShardProof {
  count : Int32
  revision : Int32
  index : Int32
  siblings : Array[Array[String]]
}

///|
pub fn ShardProof::verify(
  self : ShardProof,
  path : String,
  digest : String,
  expected : String,
  sha256 : (String) -> String,
) -> Bool {
  guard self.index >= 0 &&
    self.index < self.count &&
    valid_manifest_digest(expected) else {
    return false
  }
  guard shard_leaf(path, digest, sha256) is Some(leaf) else { return false }
  let mut current = leaf
  let mut index = self.index
  let mut width = self.count
  // A singleton also has a level-1 parent.
  for level, siblings in self.siblings {
    let slot = index / 16
    let size = (width - slot * 16).min(16)
    guard siblings.length() == size - 1 else { return false }
    let children = siblings.copy()
    children.insert(index % 16, current)
    guard shard_parent(level + 1, slot, children, sha256) is Some(parent) else {
      return false
    }
    current = parent
    width = (width - 1) / 16 + 1
    index = slot
    if width == 1 {
      return level + 1 == self.siblings.length() &&
        shard_receipt(self.count, self.revision, current, sha256) ==
        Some(expected)
    }
  }
  false
}

///|
/// Compute the MFD1 root of a small named inventory independently of the
/// storage adapter. The caller supplies content digests and SHA-256 over
/// UTF-8. Names must be unique canonical paths. Ordering is by UTF-8 bytes,
/// even on UTF-16 targets. Neither input array is modified.
pub fn shard_inventory_root(
  names : Array[String],
  digests : Array[String],
  sha256 : (String) -> String,
) -> String? {
  if names.is_empty() || names.length() != digests.length() {
    return None
  }
  let entries = []
  for i, name in names {
    guard shard_leaf(name, digests[i], sha256) is Some(digest) else {
      return None
    }
    entries.push((@utf8.encode(name), digest))
  }
  // Bytes.compare can order by length first. MFD1 compares unsigned UTF-8
  // octets up to the first difference, then breaks prefix ties by length.
  fn order(left : Bytes, right : Bytes) -> Int32 {
    for i in 0..<left.length().min(right.length()) {
      if left[i] != right[i] {
        return left[i].compare(right[i])
      }
    }
    left.length().compare(right.length())
  }
  entries.sort_by((x, y) => order(x.0, y.0))
  for i in 1..<entries.length() {
    if entries[i - 1].0 == entries[i].0 {
      return None
    }
  }
  let mut layer = entries.map(x => x.1)
  for level in 1..<=8 {
    let next = []
    for i = 0; i < layer.length(); i = i + 16 {
      let children = layer[i:(i + 16).min(layer.length())].to_owned()
      guard shard_parent(level, next.length(), children, sha256) is Some(parent) else {
        return None
      }
      if !valid_manifest_digest(parent) {
        return None
      }
      next.push(parent)
    }
    if next.length() == 1 {
      return Some(next[0])
    }
    layer = next
  }
  None
}
