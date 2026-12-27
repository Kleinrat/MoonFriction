///|
/// MFDI1 is a disposable local accelerator for the portable MFD1 inventory.
/// A leaf row has no pointer. A branch row stores a child's last UTF-8 path,
/// MFD1 digest, file offset, length, and checksum of the serialized page.
type PageRow = (String, String, Int32, Int32, String)

///|
fn[T] checked_index(value : Result[T, String]) -> T raise HostError {
  match value {
    Ok(v) => v
    Err(message) => raise Invalid(message)
  }
}

///|
priv struct DiskIndex {
  file : @fs.File
  mut head : @core.IndexHeader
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
  head : @core.IndexHeader,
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
  let head = checked_index(
    @core.IndexHeader::recover(bytes, size.to_int(), expected, sha),
  )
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
async fn DiskIndex::commit(self : DiskIndex, head : @core.IndexHeader) -> Unit {
  self.flush()
  self.file.sync()
  let header = checked_index(head.encode(sha))
  ensure(
    header.length() == 4096 && single_link(self.file.fd()),
    "Index is no longer private",
  )
  self.file.at(head.slot().to_int64()).write(header)
  self.file.sync()
  self.written += 4096
  self.head = head
}

///|
async fn DiskIndex::append(
  self : DiskIndex,
  level : Int32,
  slot : Int32,
  rows : Array[PageRow],
) -> PageRow {
  let root = checked_index(@core.index_page_hash(rows, level, slot, sha))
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
  let (_, _, offset, length, _) = page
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
  checked_index(self.head.decode_page(page, level, slot, bytes, sha))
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
    let basic : @core.IndexHeader = {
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
    let mut total = @core.index_base_bytes(basic.revision)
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
            total += @core.index_entry_bytes(name)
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
