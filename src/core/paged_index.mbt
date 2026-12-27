///|
/// Synchronous, byte-addressed storage. The caller serializes operations on
/// the same backing object across processes or independent PageStore values.
/// read must return exactly length bytes. write may extend the store, filling
/// holes with zeroes. sync makes all preceding writes durable and ordered.
struct PageStore {
  size : () -> Result[Int32, String]
  read : (Int32, Int32) -> Result[Bytes, String]
  write : (Int32, Bytes) -> Result[Unit, String]
  sync : () -> Result[Unit, String]
  mut busy : Bool
}

///|
pub fn PageStore::new(
  size : () -> Result[Int32, String],
  read : (Int32, Int32) -> Result[Bytes, String],
  write : (Int32, Bytes) -> Result[Unit, String],
  sync : () -> Result[Unit, String],
) -> PageStore {
  { size, read, write, sync, busy: false, }
}

///|
/// An MFDI1 index over a trusted MFD1 inventory. All hash callbacks supply
/// lowercase SHA-256 of UTF-8. File contents and path aliases are checked by
/// the host. Keep receipts separately from this disposable local cache.
struct PagedIndex {
  store : PageStore
  sha : (String) -> String
  mut head : IndexHeader
  mut token : String
  mut uncertain : Bool
}

///|
priv struct PageWriter {
  store : PageStore
  sha : (String) -> String
  mut next : Int32
  mut pages : Int32
}

///|
fn PageWriter::append(
  self : PageWriter,
  rows : Array[IndexRow],
  level : Int32,
  slot : Int32,
) -> IndexRow raise PageFailure {
  let root = page_result(index_page_hash(rows, level, slot, self.sha))
  let text = @json.to_json(rows).stringify()
  let raw = @utf8.encode(text)
  let start = self.next
  guard index_page_fits(start, raw.length(), 1073741824) else {
    raise PageError("MFDI1 page or index exceeds the size limit")
  }
  let seal = (self.sha)(text)
  guard valid_manifest_digest(seal) else {
    raise PageError("Invalid page digest")
  }
  page_result((self.store.write)(start, raw))
  self.next += raw.length()
  self.pages += 1
  (rows[rows.length() - 1].0, root, start, raw.length(), seal)
}

///|
/// The inactive slot is the only in-place write. Even on a short page write,
/// the old root and every page it references remain untouched.
fn PageWriter::publish(
  self : PageWriter,
  head : IndexHeader,
) -> Unit raise PageFailure {
  let raw = page_result(head.encode(self.sha))
  page_result((self.store.sync)())
  page_result((self.store.write)(head.slot(), raw))
  page_result((self.store.sync)())
}

///|
fn PageStore::load_head(
  self : PageStore,
  expected : String,
  sha : (String) -> String,
) -> IndexHeader raise PageFailure {
  let size = page_result((self.size)())
  guard size >= 8192 && size <= 1073741824 else {
    raise PageError("Invalid index size")
  }
  let bytes = page_result((self.read)(0, 8192))
  page_result(IndexHeader::recover(bytes, size, expected, sha))
}

///|
fn PagedIndex::read_page(
  self : PagedIndex,
  page : IndexRow,
  level : Int32,
  slot : Int32,
) -> Array[IndexRow] raise PageFailure {
  let head = self.head
  guard index_page_fits(page.2, page.3, head.offset + head.length) else {
    raise PageError("Invalid MFDI1 page range")
  }
  let bytes = page_result((self.store.read)(page.2, page.3))
  let rows = page_result(head.decode_page(page, level, slot, bytes, self.sha))
  if level == 1 && head.count <= 16 {
    let mut size = index_base_bytes(head.revision)
    for row in rows {
      size += index_entry_bytes(row.0)
    }
    guard size == head.json_bytes else {
      raise PageError("Index portable byte count mismatch")
    }
  }
  rows
}

///|
fn PagedIndex::refresh(self : PagedIndex) -> Unit raise PageFailure {
  guard !self.uncertain else {
    raise PageError("Reopen the index after a failed commit")
  }
  let current = self.store.load_head(self.token, self.sha)
  guard current == self.head else {
    raise PageError("Reopen the replaced index")
  }
}

///|
/// Recover the newest intact commit. This checks the root page immediately,
/// all other pages on access. Use materialize for a full inventory check.
pub fn PagedIndex::open(
  store : PageStore,
  expected : String,
  sha : (String) -> String,
) -> Result[PagedIndex, String] {
  guard !store.busy else { return Err("Reentrant PageStore operation") }
  store.busy = true
  defer {
    store.busy = false
  }
  try {
    let head = store.load_head(expected, sha)
    let index : PagedIndex = {
      store,
      sha,
      head,
      token: expected,
      uncertain: false,
    }
    ignore(index.read_page(head.page(), head.height(), 0))
    Ok(index)
  } catch {
    PageError(message) => Err(message)
  }
}

///|
/// Build a new index in an empty, private store. Publish the store to readers
/// only after success. Rebuild into another empty store to compact it.
pub fn PagedIndex::create(
  store : PageStore,
  tree : ShardTree,
  sha : (String) -> String,
) -> Result[PagedIndex, String] {
  guard !store.busy else { return Err("Reentrant PageStore operation") }
  guard tree.count() <= 100000 else { return Err("Too many MFDI1 paths") }
  store.busy = true
  defer {
    store.busy = false
  }
  let expected = tree.receipt()
  let revision = tree.revision()
  let root = tree.root()
  let files = tree.entries()
  try {
    guard page_result((store.size)()) == 0 else {
      raise PageError("Index creation requires empty storage")
    }
    let writer : PageWriter = { store, sha, next: 8192, pages: 0, }
    let mut total = index_base_bytes(revision)
    let mut previous : Array[IndexRow] = []
    let mut width = files.length()
    let mut level = 1
    while true {
      let layer = []
      for i = 0; i < width; i = i + 16 {
        let rows = []
        for j in i..<(i + 16).min(width) {
          if level == 1 {
            let (name, digest) = files[j]
            guard @utf8.encode(name).length() <= 4096 else {
              raise PageError("Index path exceeds 4096 UTF-8 bytes")
            }
            total += index_entry_bytes(name)
            guard total <= 33554432 else {
              raise PageError("Portable state exceeds 32 MiB")
            }
            rows.push((name, digest, 0, 0, ""))
          } else {
            rows.push(previous[j])
          }
        }
        layer.push(writer.append(rows, level, i / 16))
      }
      previous = layer
      width = layer.length()
      if width == 1 {
        break
      }
      level += 1
    }
    let page = previous[0]
    let head : IndexHeader = {
      format: "MFDI1",
      count: files.length(),
      revision,
      root: page.1,
      offset: page.2,
      length: page.3,
      seal: page.4,
      json_bytes: total,
    }
    guard root == head.root && page_result(head.receipt(sha)) == expected else {
      raise PageError("Index does not match the original tree")
    }
    writer.publish(head)
    Ok({ store, sha, head, token: expected, uncertain: false, })
  } catch {
    PageError(message) => Err(message)
  }
}

///|
/// Last acknowledged receipt on this handle. A failed commit may still be
/// durable. Resolve that ambiguity by reopening from a trusted receipt.
pub fn PagedIndex::receipt(self : PagedIndex) -> String {
  self.token
}

///|
fn index_branch(
  rows : Array[IndexRow],
  name : String,
  level : Int32,
) -> Int32 raise PageFailure {
  let key = @utf8.encode(name)
  match rows.binary_search_by(row => shard_order(@utf8.encode(row.0), key)) {
    Ok(i) => i
    Err(i) if level > 1 && i < rows.length() => i
    _ => raise PageError("Unknown shard: " + name)
  }
}

///|
/// Read one authenticated path without visiting sibling pages.
pub fn PagedIndex::digest(
  self : PagedIndex,
  name : String,
) -> Result[String, String] {
  guard !self.store.busy else { return Err("Reentrant PageStore operation") }
  self.store.busy = true
  defer {
    self.store.busy = false
  }
  try {
    self.refresh()
    let mut page = self.head.page()
    let mut slot = 0
    for level = self.head.height(); level > 0; level = level - 1 {
      let rows = self.read_page(page, level, slot)
      let branch = index_branch(rows, name, level)
      page = rows[branch]
      slot = slot * 16 + branch
    }
    guard page.0 == name else { raise PageError("Inconsistent index spelling") }
    Ok(page.1)
  } catch {
    PageError(message) => Err(message)
  }
}

///|
fn PagedIndex::collect(
  self : PagedIndex,
  page : IndexRow,
  level : Int32,
  slot : Int32,
  files : Array[(String, String)],
) -> Unit raise PageFailure {
  let rows = self.read_page(page, level, slot)
  for i, entry in rows {
    if level == 1 {
      if files.last() is Some(previous) &&
        shard_order(@utf8.encode(previous.0), @utf8.encode(entry.0)) >= 0 {
        raise PageError("Noncanonical index order")
      }
      files.push((entry.0, entry.1))
    } else {
      self.collect(entry, level - 1, slot * 16 + i, files)
    }
  }
}

///|
/// Read every page, check canonical order, length and receipt, and return a
/// detached tree. This checks the inventory, not the current files.
pub fn PagedIndex::materialize(self : PagedIndex) -> Result[ShardTree, String] {
  guard !self.store.busy else { return Err("Reentrant PageStore operation") }
  self.store.busy = true
  defer {
    self.store.busy = false
  }
  try {
    self.refresh()
    let head = self.head
    let files = []
    self.collect(head.page(), head.height(), 0, files)
    let mut total = index_base_bytes(head.revision)
    for file in files {
      total += index_entry_bytes(file.0)
    }
    guard total == head.json_bytes else {
      raise PageError("Index portable byte count mismatch")
    }
    let tree = page_result(
      ShardTree::new(files, self.sha, revision=head.revision),
    )
    guard tree.receipt() == self.token else {
      raise PageError("Full inventory receipt mismatch")
    }
    Ok(tree)
  } catch {
    PageError(message) => Err(message)
  }
}

///|
priv struct PagePatch {
  writer : PageWriter
  mut changed : Int32
  mut inspected : Int32
  mut inventory_bytes : Int32
}

///|
/// Group edits before descending. Every affected page is visited once and
/// appended only when a descendant actually changes.
fn PagedIndex::patch(
  self : PagedIndex,
  page : IndexRow,
  level : Int32,
  slot : Int32,
  changes : Array[(String, String)],
  patch : PagePatch,
) -> IndexRow raise PageFailure {
  let rows = self.read_page(page, level, slot)
  let mut changed = false
  if level == 1 {
    patch.inspected += rows.length()
    for row in rows {
      patch.inventory_bytes += index_entry_bytes(row.0)
    }
    for change in changes {
      let i = index_branch(rows, change.0, level)
      guard rows[i].0 == change.0 else {
        raise PageError("Inconsistent index spelling")
      }
      if rows[i].1 != change.1 {
        rows[i] = (change.0, change.1, 0, 0, "")
        patch.changed += 1
        changed = true
      }
    }
  } else {
    let groups : Map[Int32, Array[(String, String)]] = Map([])
    for change in changes {
      let i = index_branch(rows, change.0, level)
      groups.get_or_init(i, () => []).push(change)
    }
    for i, batch in groups {
      let child = self.patch(rows[i], level - 1, slot * 16 + i, batch, patch)
      if child.2 != rows[i].2 {
        changed = true
        rows[i] = child
      }
    }
  }
  if changed {
    patch.writer.append(rows, level, slot)
  } else {
    page
  }
}

///|
/// Apply trusted content changes to existing paths, checking the current
/// receipt again before writing. No-op edits never publish a new header.
/// After a write or sync error, reopen with independent trusted evidence.
pub fn PagedIndex::apply(
  self : PagedIndex,
  base : String,
  changes : Array[(String, String)],
) -> Result[ShardUpdate, String] {
  guard !self.store.busy else { return Err("Reentrant PageStore operation") }
  guard base == self.token else {
    return Err("Stale or untrusted index receipt")
  }
  let head = self.head
  guard !changes.is_empty() && changes.length() <= head.count else {
    return Err("Expected a nonempty change list within the index size")
  }
  let changes = changes.copy()
  let seen = Map([])
  for item in changes {
    if seen.contains(item.0) ||
      !valid_manifest_digest(item.1) ||
      @utf8.encode(item.0).length() > 4096 {
      return Err("Duplicate path or invalid change")
    }
    seen[item.0] = true
  }
  self.store.busy = true
  defer {
    self.store.busy = false
  }
  try {
    self.refresh()
    let writer : PageWriter = {
      store: self.store,
      sha: self.sha,
      pages: 0,
      next: head.offset + head.length,
    }
    let patch : PagePatch = {
      writer,
      changed: 0,
      inspected: 0,
      inventory_bytes: index_base_bytes(head.revision),
    }
    let page = self.patch(head.page(), head.height(), 0, changes, patch)
    if patch.inspected == head.count && patch.inventory_bytes != head.json_bytes {
      raise PageError("Index portable byte count mismatch")
    }
    if patch.changed > 0 {
      guard head.revision < 2147483647 else {
        raise PageError("Revision exhausted")
      }
      let revision = head.revision + 1
      let next : IndexHeader = {
        ..head,
        revision,
        root: page.1,
        offset: page.2,
        length: page.3,
        seal: page.4,
        json_bytes: head.json_bytes +
        index_base_bytes(revision) -
        index_base_bytes(head.revision),
      }
      let token = page_result(next.receipt(self.sha))
      self.uncertain = true
      writer.publish(next)
      self.head = next
      self.token = token
      self.uncertain = false
    }
    Ok({
      changed: patch.changed,
      branches: writer.pages,
      revision: self.head.revision,
      root: self.head.root,
      receipt: self.token,
    })
  } catch {
    PageError(message) => Err(message)
  }
}
