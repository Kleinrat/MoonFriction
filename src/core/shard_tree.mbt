///|
/// A fixed MFD1 inventory in canonical path order. Levels include the leaves.
/// The callback must return lowercase SHA-256 of its UTF-8 input.
struct ShardTree {
  hashes : Array[String]
  names : Array[String]
  positions : Map[String, Int32]
  levels : Array[Array[Bytes]]
  sha : (String) -> String
  mut version : Int32
  mut token : String
  mut busy : Bool
}

///|
/// Cache each derived node in 32 bytes. The hash callback, proofs, receipts
/// and public inventory still use exactly the original lowercase hex text.
/// Check that contract first because the hex decoder also accepts uppercase.
fn pack_node(digest : String) -> Bytes? {
  guard valid_manifest_digest(digest) else { return None }
  Some(@hex.decode(digest) catch { _ => return None })
}

///|
/// Branches count distinct parents recalculated, excluding leaves and receipt.
#derive(Eq, Debug, ToJson)
pub(all) struct ShardUpdate {
  changed : Int32
  branches : Int32
  revision : Int32
  root : String
  receipt : String
}

///|
/// Readback is already ordered. Compare adjacent UTF-8 paths while retaining
/// only one previous key. Copy the list before calling user-supplied hashing
/// code, which may change the caller's array. Unordered input still sorts.
fn ordered_entries(files : Array[(String, String)]) -> Array[(String, String)] {
  let mut previous = b""
  for entry in files {
    let key = @utf8.encode(entry.0)
    if shard_order(previous, key) > 0 {
      let order = files.map(item => (@utf8.encode(item.0), item))
      order.sort_by((a, b) => shard_order(a.0, b.0))
      return order.map(item => item.1)
    }
    previous = key
  }
  files.copy()
}

///|
/// Verify the receipt against a separate trusted source after reopening a
/// saved inventory. Files are (relative POSIX path, lowercase digest) pairs.
pub fn ShardTree::new(
  files : Array[(String, String)],
  sha : (String) -> String,
  revision~ : Int32 = 1,
) -> Result[ShardTree, String] {
  guard revision > 0 && !files.is_empty() else {
    return Err("Empty inventory or invalid revision")
  }
  let order = ordered_entries(files)
  let positions = Map([], capacity=files.length())
  let names = Array(capacity=files.length())
  let hashes = Array(capacity=files.length())
  let leaves = Array(capacity=files.length())
  for slot, pair in order {
    let (name, digest) = pair
    if positions.contains(name) {
      return Err("Duplicate path: " + name)
    }
    guard shard_leaf(name, digest, sha) is Some(leaf) &&
      pack_node(leaf) is Some(packed) else {
      return Err("Invalid leaf: " + name)
    }
    positions[name] = slot
    names.push(name)
    hashes.push(digest)
    leaves.push(packed)
  }
  let levels = [leaves]
  for level in 1..<=8 {
    let previous = levels[level - 1]
    let next = []
    for i = 0; i < previous.length(); i = i + 16 {
      let children = previous[i:(i + 16).min(previous.length())].map(b => {
        @hex.encode(b)
      })
      guard shard_parent(level, next.length(), children, sha) is Some(parent) &&
        pack_node(parent) is Some(packed) else {
        return Err("Invalid parent digest")
      }
      next.push(packed)
    }
    levels.push(next)
    if next.length() == 1 {
      guard shard_receipt(names.length(), revision, @hex.encode(next[0]), sha)
        is Some(token) &&
        valid_manifest_digest(token) else {
        return Err("Invalid receipt digest")
      }
      return Ok({
        hashes,
        names,
        positions,
        levels,
        sha,
        token,
        version: revision,
        busy: false,
      })
    }
  }
  Err("MFD1 inventory is too large")
}

///|
/// Read one canonical entry without allocating the whole inventory.
/// This is a live lookup. Do not apply changes while serializing a revision.
pub fn ShardTree::entry_at(
  self : ShardTree,
  index : Int32,
) -> (String, String)? {
  guard index >= 0 && index < self.names.length() else { return None }
  Some((self.names[index], self.hashes[index]))
}

///|
/// Return a detached snapshot. No mutable internal tree arrays are exposed.
pub fn ShardTree::entries(self : ShardTree) -> Array[(String, String)] {
  Array::makei(self.names.length(), i => (self.names[i], self.hashes[i]))
}

///|
pub fn ShardTree::count(self : ShardTree) -> Int32 {
  self.names.length()
}

///|
pub fn ShardTree::root(self : ShardTree) -> String {
  @hex.encode(self.levels[self.levels.length() - 1][0])
}

///|
pub fn ShardTree::receipt(self : ShardTree) -> String {
  self.token
}

///|
pub fn ShardTree::revision(self : ShardTree) -> Int32 {
  self.version
}

///|
/// Find a path's zero-based position in the canonical UTF-8 inventory.
/// Fixed-path updates never change the positions.
pub fn ShardTree::index_of(self : ShardTree, path : String) -> Int32? {
  self.positions.get(path)
}

///|
pub fn ShardTree::digest(self : ShardTree, path : String) -> String? {
  self.positions.get(path).map(i => self.hashes[i])
}

///|
pub fn ShardTree::proof(self : ShardTree, path : String) -> ShardProof? {
  guard self.positions.get(path) is Some(index) else { return None }
  let siblings = []
  let mut cursor = index
  for level in 0..<(self.levels.length() - 1) {
    let values = self.levels[level]
    let start = cursor / 16 * 16
    let layer = []
    for i in start..<(start + 16).min(values.length()) {
      if i != cursor {
        layer.push(@hex.encode(values[i]))
      }
    }
    siblings.push(layer)
    cursor /= 16
  }
  Some({ index, revision: self.version, count: self.names.length(), siblings, })
}

///|
/// Apply a trusted change list to the fixed inventory. Only the caller can
/// establish whether this list is complete and the bytes match its hashes.
/// No visible state changes until all affected ancestors have been computed.
pub fn ShardTree::apply(
  self : ShardTree,
  base : String,
  changes : Array[(String, String)],
) -> Result[ShardUpdate, String] {
  if self.busy {
    return Err("Cannot re-enter ShardTree.apply")
  }
  if self.token != base {
    return Err("Stale or untrusted shard receipt")
  }
  if changes.is_empty() {
    return Err("Expected a nonempty change list")
  }
  self.busy = true
  defer {
    self.busy = false
  }
  let requested : Map[Int32, String] = Map([])
  for item in changes {
    let (name, digest) = item
    guard self.positions.get(name) is Some(index) else {
      return Err("Unknown shard: " + name)
    }
    if requested.contains(index) || !valid_manifest_digest(digest) {
      return Err("Duplicate path or invalid digest: " + name)
    }
    requested[index] = digest
  }
  let leaves : Map[Int32, Bytes] = Map([])
  for index, digest in requested {
    if self.hashes[index] == digest {
      continue
    }
    guard shard_leaf(self.names[index], digest, self.sha) is Some(leaf) &&
      pack_node(leaf) is Some(packed) else {
      return Err("Invalid leaf digest")
    }
    leaves[index] = packed
  }
  if leaves.is_empty() {
    return Ok({
      changed: 0,
      branches: 0,
      revision: self.version,
      root: self.root(),
      receipt: self.token,
    })
  }
  guard self.version < 2147483647 else { return Err("Revision exhausted") }
  let mut branches = 0
  let patch = [leaves]
  for level in 1..<self.levels.length() {
    let previous = self.levels[level - 1]
    let replacements = patch[level - 1]
    let parents : Map[Int32, Bytes] = Map([])
    for index, _ in replacements {
      let slot = index / 16
      if parents.contains(slot) {
        continue
      }
      let children = []
      let start = slot * 16
      for i in start..<(start + 16).min(previous.length()) {
        children.push(@hex.encode(replacements.get(i).unwrap_or(previous[i])))
      }
      guard shard_parent(level, slot, children, self.sha) is Some(parent) &&
        pack_node(parent) is Some(packed) else {
        return Err("Invalid updated parent")
      }
      parents[slot] = packed
      branches += 1
    }
    patch.push(parents)
  }
  let root = @hex.encode(patch[patch.length() - 1][0])
  let revision = self.version + 1
  guard shard_receipt(self.names.length(), revision, root, self.sha)
    is Some(receipt) &&
    valid_manifest_digest(receipt) else {
    return Err("Invalid updated receipt")
  }
  for index, digest in requested {
    self.hashes[index] = digest
  }
  for level, replacements in patch {
    for index, digest in replacements {
      self.levels[level][index] = digest
    }
  }
  self.version = revision
  self.token = receipt
  Ok({ changed: leaves.length(), branches, revision, root, receipt, })
}
