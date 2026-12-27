///|
/// Structural edits belong to a separate command. Never interpret a typo in
/// the fixed-path update protocol as permission to create or remove a file.
#derive(@json.FromJson)
priv struct IndexEdits {
  base : String
  files : Array[(String, String)]
  add : Array[(String, String)]
  remove : Array[String]
  rename : Array[(String, String)]
}

///|
priv enum IndexOperation {
  AddFile(String)
  RemoveFile(String?)
  ChangeFile(String)
}

///|
/// Walk real directory entries as in Delivery::hash. A missing parent also
/// proves absence, and its containing directory stays watched until commit.
async fn Delivery::require_absent(self : Delivery, name : String) -> Unit {
  let mut full = self.base
  for part in local_parts(name, strict=true) {
    if !self.list(full).contains(part) {
      return
    }
    full = joined(full, part)
  }
  raise Invalid("Removed path still exists: " + name)
}

///|
async fn IndexEdits::operations(
  self : IndexEdits,
  delivery : Delivery,
  count : Int32,
) -> Array[(Bytes, String, IndexOperation)] {
  let before = self.files.length() + self.rename.length() + self.remove.length()
  let after = count + self.add.length() - self.remove.length()
  ensure(
    before + self.add.length() > 0 &&
    before <= count &&
    after >= 1 &&
    after <= 100000,
    "Expected a nonempty edit plan leaving 1..100000 files",
  )
  let seen = Map([])
  fn unique(name : String) -> Unit raise HostError {
    ignore(local_parts(name, strict=true))
    ensure(
      @utf8.encode(name).length() <= 4096,
      "Index path exceeds 4096 UTF-8 bytes",
    )
    ensure(!seen.contains(name), "Repeated edit path: " + name)
    seen[name] = true
  }
  for (name, _) in self.files {
    unique(name)
  }
  for (name, _) in self.add {
    unique(name)
  }
  for name in self.remove {
    unique(name)
  }
  for (name, next) in self.rename {
    unique(name)
    unique(next)
  }
  let ops : Array[(Bytes, String, IndexOperation)] = []
  for changes in [self.files, self.add] {
    for (name, digest) in changes {
      ensure(
        @core.shard_leaf(name, digest, sha) is Some(_) &&
        delivery.hash(name) == digest,
        "Unapproved file checksum: " + name,
      )
    }
  }
  for (name, digest) in self.files {
    ops.push((@utf8.encode(name), name, ChangeFile(digest)))
  }
  for (name, digest) in self.add {
    ops.push((@utf8.encode(name), name, AddFile(digest)))
  }
  for name in self.remove {
    delivery.require_absent(name)
    ops.push((@utf8.encode(name), name, RemoveFile(None)))
  }
  for (name, next) in self.rename {
    delivery.require_absent(name)
    let digest = delivery.hash(next)
    ops.push((@utf8.encode(name), name, RemoveFile(Some(digest))))
    ops.push((@utf8.encode(next), next, AddFile(digest)))
  }
  ops.sort_by((a, b) => a.0.lexical_compare(b.0))
  ops
}

///|
/// A rank lookup caches only the current route. Old pages remain readable
/// through the committed header until the new root has been synced.
priv struct IndexCursor {
  index : DiskIndex
  cache : Array[(Int32, Array[PageRow])]
  inspected : Map[Int32, Bool]
  mut portable : Int32
}

///|
async fn IndexCursor::rows(
  self : IndexCursor,
  level : Int32,
  slot : Int32,
) -> Array[PageRow] {
  let (cached, rows) = self.cache[level]
  if cached == slot {
    return rows
  }
  let head = self.index.head
  let page = if level == head.height() {
    head.page()
  } else {
    self.rows(level + 1, slot / 16)[slot % 16]
  }
  let rows = self.index.read(page, level, slot)
  if level == 1 && !self.inspected.contains(slot) {
    self.inspected[slot] = true
    for row in rows {
      self.portable += @core.index_entry_bytes(row.0)
    }
  }
  self.cache[level] = (slot, rows)
  rows
}

///|
async fn IndexCursor::entry(self : IndexCursor, at : Int32) -> PageRow {
  self.rows(1, at / 16)[at % 16]
}

///|
/// Separators guide the search. Check both real neighbors of an insertion
/// point so a damaged separator cannot silently change canonical ordering.
async fn IndexCursor::locate(
  self : IndexCursor,
  key : Bytes,
) -> (Int32, String?) {
  let head = self.index.head
  let mut slot = 0
  for level = head.height(); level > 0; level = level - 1 {
    let rows = self.rows(level, slot)
    let n = match
      rows.binary_search_by(row => @utf8.encode(row.0).lexical_compare(key)) {
      Ok(i) => i
      Err(i) => i
    }
    slot = slot * 16 + (if level == 1 { n } else { n.min(rows.length() - 1) })
  }
  if slot > 0 {
    ensure(
      @utf8.encode(self.entry(slot - 1).0).lexical_compare(key) < 0,
      "Inconsistent preceding index entry",
    )
  }
  if slot == head.count {
    return (slot, None)
  }
  let row = self.entry(slot)
  let order = @utf8.encode(row.0).lexical_compare(key)
  ensure(order >= 0, "Inconsistent following index entry")
  (slot, if order == 0 { Some(row.1) } else { None })
}

///|
/// The output inventory is a sequence of references to old runs interleaved
/// with single new leaves. This plan scales with edits, not with file count.
priv struct IndexRun {
  end : Int32
  shift : Int32
  replacement : PageRow?
}

///|
priv struct IndexRewrite {
  cursor : IndexCursor
  runs : Array[IndexRun]
  count : Int32
  height : Int32
}

///|
/// MFD1 includes the level and absolute slot in every branch hash. Reuse
/// entire subtrees only when rank and extent agree. A net insertion can
/// force the whole suffix to be repacked, even if its files are untouched.
async fn IndexRewrite::emit(
  self : IndexRewrite,
  level : Int32,
  slot : Int32,
  capacity : Int32,
) -> PageRow {
  let start = slot * capacity
  let end = (start + capacity).min(self.count)
  let head = self.cursor.index.head
  let offset = match
    self.runs.binary_search_by(run => run.end.compare(start + 1)) {
    Ok(i) => i
    Err(i) => i
  }
  let run = self.runs[offset]
  // Every generation needs a newly appended root, even after height loss.
  if level < self.height &&
    run.replacement is None &&
    run.shift == 0 &&
    run.end >= end &&
    end == (start + capacity).min(head.count) {
    if level < head.height() {
      return self.cursor.rows(level + 1, slot / 16)[slot % 16]
    }
    if level == head.height() {
      let old = self.cursor.rows(level, 0)
      return (
        old[old.length() - 1].0,
        head.root,
        head.offset,
        head.length,
        head.seal,
      )
    }
  }
  let rows = []
  if level == 1 {
    let mut i = offset
    for rank in start..<end {
      if rank == self.runs[i].end {
        i += 1
      }
      let segment = self.runs[i]
      let row = match segment.replacement {
        Some(row) => row
        None => self.cursor.entry(rank + segment.shift)
      }
      rows.push(row)
    }
  } else {
    let child = capacity / 16
    for j = start; j < end; j = j + child {
      rows.push(self.emit(level - 1, j / child, child))
    }
  }
  self.cursor.index.append(level, slot, rows)
}

///|
async fn DiskIndex::edit(
  self : DiskIndex,
  delivery : Delivery,
  plan : IndexEdits,
) -> Json {
  let head = self.head
  let operations = plan.operations(delivery, head.count)
  let cursor : IndexCursor = {
    index: self,
    cache: Array::make(head.height() + 1, (-1, [])),
    inspected: Map([]),
    portable: @core.index_base_bytes(head.revision),
  }
  let count = head.count + plan.add.length() - plan.remove.length()
  let runs : Array[IndexRun] = []
  let mut previous = 0
  let mut written = 0
  let mut size = head.json_bytes
  let mut changed = 0
  for (key, name, op) in operations {
    let (rank, old) = cursor.locate(key)
    ensure(rank >= previous, "Inconsistent index order")
    let next = match op {
      AddFile(digest) => {
        ensure(old is None, "Path already in index: " + name)
        size += @core.index_entry_bytes(name)
        Some(digest)
      }
      RemoveFile(required) => {
        ensure(old is Some(_), "Unknown shard: " + name)
        ensure(
          required is None || old == required,
          "Renamed file has different content: " + name,
        )
        size -= @core.index_entry_bytes(name)
        None
      }
      ChangeFile(digest) => {
        ensure(old is Some(_), "Unknown shard: " + name)
        if old == Some(digest) {
          continue
        }
        Some(digest)
      }
    }
    if rank > previous {
      runs.push({
        end: written + rank - previous,
        shift: previous - written,
        replacement: None,
      })
      written += rank - previous
    }
    previous = rank + (if old is Some(_) { 1 } else { 0 })
    if next is Some(digest) {
      written += 1
      runs.push({
        end: written,
        shift: 0,
        replacement: Some((name, digest, 0, 0, "")),
      })
    }
    changed += 1
  }
  if previous < head.count {
    runs.push({
      end: written + head.count - previous,
      shift: previous - written,
      replacement: None,
    })
    written += head.count - previous
  }
  ensure(written == count, "Invalid resulting index size")
  if changed > 0 {
    ensure(head.revision < 2147483647, "Revision exhausted")
    let revision = head.revision + 1
    size += @core.index_base_bytes(revision) -
      @core.index_base_bytes(head.revision)
    ensure(
      size >= @core.index_base_bytes(revision) + 73 * count && size <= 33554432,
      "Portable state exceeds 32 MiB or has an inconsistent size",
    )
    let next = { ..head, count, revision, json_bytes: size, }
    let height = next.height()
    let rewrite : IndexRewrite = { cursor, runs, count, height, }
    let mut capacity = 16
    for _ in 1..<height {
      capacity *= 16
    }
    let root = rewrite.emit(height, 0, capacity)
    cursor.check_size()
    delivery.finish()
    self.commit({
      ..next,
      root: root.1,
      offset: root.2,
      length: root.3,
      seal: root.4,
    })
  } else {
    cursor.check_size()
    delivery.finish()
  }
  self.response(
    "edit-index",
    delivery,
    selected=true,
    changed=changed - plan.rename.length(),
  )
}

///|
fn IndexCursor::check_size(self : IndexCursor) -> Unit raise HostError {
  if self.inspected.length() == (self.index.head.count + 15) / 16 {
    ensure(
      self.portable == self.index.head.json_bytes,
      "Index portable byte count mismatch",
    )
  }
}
