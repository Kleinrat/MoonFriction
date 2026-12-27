///|
/// MFDI1 is a disposable local accelerator for the portable MFD1 inventory.
/// A leaf row has no pointer. A branch row stores a child's last UTF-8 path,
/// MFD1 digest, file offset, length, and checksum of the serialized page.
type PageRow = (String, String, Int32, Int32, String)

///|
#derive(@json.FromJson, ToJson)
priv struct IndexHead {
  format : String
  count : Int32
  revision : Int32
  root : String
  offset : Int32
  length : Int32
  seal : String
  json_bytes : Int32
}

///|
fn IndexHead::receipt(self : IndexHead) -> String raise HostError {
  guard self.format == "MFDI1" &&
    self.count > 0 &&
    self.count <= 100000 &&
    self.json_bytes >= inventory_base_bytes(self.revision) + 73 * self.count &&
    self.json_bytes <= 33554432 &&
    @core.shard_receipt(self.count, self.revision, self.root, sha)
    is Some(token) else {
    raise Invalid("Malformed index header")
  }
  token
}

///|
fn IndexHead::page(self : IndexHead) -> PageRow {
  ("", self.root, self.offset, self.length, self.seal)
}

///|
fn IndexHead::root_fits(self : IndexHead, limit : Int32) -> Bool {
  limit >= 8192 &&
  self.offset >= 8192 &&
  self.length > 0 &&
  self.length <= 524288 &&
  self.offset <= limit - self.length
}

///|
fn IndexHead::height(self : IndexHead) -> Int32 {
  let mut level = 1
  let mut capacity = 16
  while capacity < self.count {
    level += 1
    capacity *= 16
  }
  level
}

///|
/// The root page ends the committed prefix. Recoverable tail bytes may be
/// overwritten at the next update. A valid but truncated newest revision
/// must fail, never silently select an earlier revision to satisfy --expect.
fn head_slot(revision : Int32) -> Int32 {
  (1 - revision % 2) * 4096
}

///|
fn head_bytes(head : IndexHead) -> Bytes {
  let body = @json.to_json(head).stringify().pad_end(4032, ' ')
  @utf8.encode(sha(body) + body)
}

///|
fn decode_head(raw : BytesView, at : Int32) -> IndexHead? raise {
  let value = @utf8.decode(raw, ignore_bom=false) catch { _ => return None }
  guard value.length() == 4096 &&
    value[:64].to_owned() == sha(value[64:].to_owned()) else {
    return None
  }
  let document = parse_strict(value[64:].to_owned(), "MFDI1 header")
  shape(
    document,
    [
      "format", "count", "revision", "root", "offset", "length", "seal", "json_bytes",
    ],
    "MFDI1 header",
  )
  let head : IndexHead = @json.from_json(document)
  ignore(head.receipt())
  ensure(head_slot(head.revision) == at, "MFDI1 revision in the wrong slot")
  Some(head)
}

///|
priv struct DiskIndex {
  file : @fs.File
  mut head : IndexHead
  mut next : Int32
  mut reads : Int32
  mut read_bytes : Int64
  mut writes : Int32
  mut written : Int32
  buffer : @buffer.Buffer
}

///|
fn DiskIndex::new(
  file : @fs.File,
  head : IndexHead,
  start : Int32,
) -> DiskIndex {
  {
    file,
    head,
    next: start,
    reads: 0,
    read_bytes: 0L,
    writes: 0,
    written: 0,
    buffer: @buffer.Buffer(capacity=65536),
  }
}

///|
async fn open_index(
  file : @fs.File,
  expected : String,
  writer : Bool,
) -> DiskIndex {
  ensure(
    file.kind() == Regular && single_link(file.fd()),
    "Expected a single-link index",
  )
  ensure(
    file.try_lock(if writer { Exclusive } else { Shared }),
    "Index is busy. Retry after the other process finishes.",
  )
  let size = file.size()
  ensure(size >= 8192L && size <= 1073741824L, "Invalid index size")
  let bytes = file.at(0L).read_exactly(8192)
  let head = match
    (decode_head(bytes[:4096], 0), decode_head(bytes[4096:], 4096)) {
    (None, None) =>
      raise Invalid("No valid MFDI1 header. Rebuild from a trusted inventory.")
    (Some(a), None) | (None, Some(a)) => a
    (Some(a), Some(b)) => {
      let (older, newer) = if a.revision > b.revision { (b, a) } else { (a, b) }
      // Every commit appends a new root after the previous committed prefix.
      ensure(
        older.revision == newer.revision - 1 &&
        older.count == newer.count &&
        older.root_fits(newer.offset),
        "Inconsistent index generations",
      )
      newer
    }
  }
  ensure(head.receipt() == expected, "Stale or untrusted index receipt")
  ensure(head.root_fits(size.to_int()), "Truncated index root")
  let result = DiskIndex::new(file, head, head.offset + head.length)
  result.read_bytes = 8192L
  result
}

///|
async fn DiskIndex::flush(self : DiskIndex) -> Unit {
  if !self.buffer.is_empty() {
    let pos = self.next - self.buffer.length()
    self.file.at(pos.to_int64()).write(self.buffer.to_bytes())
    self.buffer.reset()
  }
}

///|
async fn DiskIndex::commit(self : DiskIndex, head : IndexHead) -> Unit {
  self.flush()
  self.file.sync()
  let header = head_bytes(head)
  ensure(
    header.length() == 4096 && single_link(self.file.fd()),
    "Index is no longer private",
  )
  self.file.at(head_slot(head.revision).to_int64()).write(header)
  self.file.sync()
  self.written += 4096
  self.head = head
}

///|
fn page_hash(
  rows : Array[PageRow],
  level : Int32,
  slot : Int32,
) -> String raise HostError {
  let children = []
  for row in rows {
    if level == 1 {
      guard row.2 == 0 &&
        row.3 == 0 &&
        row.4 == "" &&
        @core.shard_leaf(row.0, row.1, sha) is Some(leaf) else {
        raise Invalid("Invalid indexed leaf")
      }
      children.push(leaf)
    } else {
      children.push(row.1)
    }
  }
  guard @core.shard_parent(level, slot, children, sha) is Some(root) else {
    raise Invalid("Invalid indexed branch")
  }
  root
}

///|
async fn DiskIndex::append(
  self : DiskIndex,
  level : Int32,
  slot : Int32,
  rows : Array[PageRow],
) -> PageRow {
  let root = page_hash(rows, level, slot)
  let text = @json.to_json(rows).stringify()
  let data = @utf8.encode(text)
  let start = self.next
  ensure(
    data.length() <= 524288 && start <= 1073741824 - data.length(),
    "Index would exceed 1 GiB. Export the current inventory and create a fresh index.",
  )
  self.buffer.write_bytesview(data)
  self.next += data.length()
  self.writes += 1
  self.written += data.length()
  if self.buffer.length() >= 65536 {
    self.flush()
  }
  (rows[rows.length() - 1].0, root, start, data.length(), sha(text))
}

///|
async fn DiskIndex::read(
  self : DiskIndex,
  page : PageRow,
  level : Int32,
  slot : Int32,
) -> Array[PageRow] {
  let (_, hash, offset, length, seal) = page
  let error = "Invalid MFDI1 page at " + offset.to_string()
  ensure(
    offset >= 8192 &&
    length > 0 &&
    length <= 524288 &&
    offset <= self.head.offset + self.head.length - length,
    error,
  )
  let bytes = self.file.at(offset.to_int64()).read_exactly(length)
  self.reads += 1
  self.read_bytes += length.to_int64()
  let text = decode(bytes, "MFDI1 page", strip_bom=false)
  ensure(sha(text) == seal, "Damaged MFDI1 page at " + offset.to_string())
  let rows : Array[PageRow] = @json.from_json(parse_strict(text, "MFDI1 page"))
  let mut width = self.head.count
  for _ in 1..<level {
    width = (width + 15) / 16
  }
  ensure(
    !rows.is_empty() && rows.length() == (width - slot * 16).min(16),
    error,
  )
  let mut previous = b""
  for row in rows {
    let name = @utf8.encode(row.0)
    ensure(name.length() <= 4096 && previous.lexical_compare(name) < 0, error)
    previous = name
    if level > 1 {
      ensure(
        row.2 >= 8192 &&
        row.3 > 0 &&
        row.3 <= 524288 &&
        row.2 <= offset - row.3 &&
        row.4.length() == 64,
        error,
      )
    }
  }
  ensure(
    (page.0 == "" || rows[rows.length() - 1].0 == page.0) &&
    page_hash(rows, level, slot) == hash,
    error,
  )
  rows
}

///|
/// Portable inventories have one LF. Subtract the first entry's unused
/// comma, then count one comma per entry. Digests are 64 lowercase ASCII.
fn inventory_base_bytes(revision : Int32) -> Int32 {
  ("{\"format\":\"MFD1-json-v1\",\"revision\":" +
  revision.to_string() +
  ",\"files\":[]}\n").length() -
  1
}

///|
fn inventory_entry_bytes(name : String) -> Int32 {
  @utf8.encode(Json::string(name).stringify()).length() + 70
}

///|
/// Build bottom up. The ordinary MFD1 implementation independently checks
/// the receipt and spelling order before writing any index page.
async fn create_index(
  tree : @core.ShardTree,
  target : String,
  delivery : Delivery,
) -> Json {
  guard @env.rand(16) is Some(random) else {
    raise Invalid("Cannot allocate temporary name")
  }
  let temporary = joined(
    directory(target),
    ".mfd-" + random.to_array().map(x => x.to_string()).join("-"),
  )
  @fs.mkdir(temporary, permission=0o700, allow_existing=false)
  defer @fs.remove(temporary, recursive=true, allow_missing=true)
  let path = joined(temporary, "index")
  let result = {
    let file = @fs.open(
      path,
      mode=ReadWrite,
      create_mode=CreateNew,
      permission=0o600,
      sync=NoSync,
    )
    defer file.close()
    let basic : IndexHead = {
      format: "MFDI1",
      count: tree.count(),
      revision: tree.revision(),
      root: tree.root(),
      offset: 0,
      length: 0,
      seal: "",
      json_bytes: 0,
    }
    let index = DiskIndex::new(file, basic, 8192)
    let mut total = inventory_base_bytes(basic.revision)
    let mut previous = []
    let mut width = tree.count()
    for level in 1..<=basic.height() {
      let layer = []
      for i = 0; i < width; i = i + 16 {
        let rows = []
        for j in i..<(i + 16).min(width) {
          if level == 1 {
            let (name, digest) = tree.entry_at(j).unwrap()
            ensure(
              @utf8.encode(name).length() <= 4096,
              "Index path exceeds 4096 UTF-8 bytes",
            )
            total += inventory_entry_bytes(name)
            rows.push((name, digest, 0, 0, ""))
          } else {
            rows.push(previous[j])
          }
        }
        layer.push(index.append(level, i / 16, rows))
      }
      previous = layer
      width = previous.length()
    }
    ensure(
      previous.length() == 1 &&
      previous[0].1 == tree.root() &&
      total <= 33554432,
      "Index is inconsistent with the portable inventory or exceeds 32 MiB",
    )
    let root = previous[0]
    index.commit({
      ..basic,
      offset: root.2,
      length: root.3,
      seal: root.4,
      json_bytes: total,
    })
    index.response("index", delivery)
  }
  @fs.rename(path, target, replace=false)
  result
}
