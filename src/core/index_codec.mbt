///|
/// Shared MFDI1 wire format for the async native file adapter and synchronous
/// PageStore implementations. Page tuples are (last path, MFD1 hash, offset,
/// byte length, seal). Leaf entries have no pointer or seal.
#derive(@json.FromJson, ToJson, Eq, Debug)
pub(all) struct IndexHeader {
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
type IndexRow = (String, String, Int32, Int32, String)

///|
priv suberror PageFailure {
  PageError(String)
}

///|
fn[T] page_result(result : Result[T, String]) -> T raise PageFailure {
  match result {
    Ok(value) => value
    Err(message) => raise PageError(message)
  }
}

///|
/// One LF, one comma per entry, less the unused first comma.
pub fn index_base_bytes(revision : Int32) -> Int32 {
  ("{\"format\":\"MFD1-json-v1\",\"revision\":" +
  revision.to_string() +
  ",\"files\":[]}\n").length() -
  1
}

///|
pub fn index_entry_bytes(name : String) -> Int32 {
  @utf8.encode(Json::string(name).stringify()).length() + 70
}

///|
pub fn IndexHeader::receipt(
  self : IndexHeader,
  sha : (String) -> String,
) -> Result[String, String] {
  guard self.format == "MFDI1" &&
    self.count > 0 &&
    self.count <= 100000 &&
    self.json_bytes >= index_base_bytes(self.revision) + 73 * self.count &&
    self.json_bytes <= 33554432 &&
    valid_manifest_digest(self.seal) &&
    shard_receipt(self.count, self.revision, self.root, sha) is Some(token) &&
    valid_manifest_digest(token) else {
    return Err("Malformed index header")
  }
  Ok(token)
}

///|
pub fn IndexHeader::page(self : IndexHeader) -> IndexRow {
  ("", self.root, self.offset, self.length, self.seal)
}

///|
fn index_page_fits(offset : Int32, length : Int32, limit : Int32) -> Bool {
  limit >= 8192 &&
  limit <= 1073741824 &&
  offset >= 8192 &&
  length > 0 &&
  length <= 524288 &&
  offset <= limit - length
}

///|
pub fn IndexHeader::height(self : IndexHeader) -> Int32 {
  let mut level = 1
  let mut width = self.count
  while width > 16 {
    width = (width - 1) / 16 + 1
    level += 1
  }
  level
}

///|
pub fn IndexHeader::slot(self : IndexHeader) -> Int32 {
  (1 - self.revision % 2) * 4096
}

///|
pub fn IndexHeader::encode(
  self : IndexHeader,
  sha : (String) -> String,
) -> Result[Bytes, String] {
  if self.receipt(sha) is Err(message) {
    return Err(message)
  }
  guard index_page_fits(self.offset, self.length, 1073741824) else {
    return Err("Invalid MFDI1 root page")
  }
  let body = @json.to_json(self).stringify().pad_end(4032, ' ')
  let digest = sha(body)
  guard valid_manifest_digest(digest) else {
    return Err("Invalid header digest")
  }
  Ok(@utf8.encode(digest + body))
}

///|
fn decode_index_slot(
  raw : BytesView,
  at : Int32,
  sha : (String) -> String,
) -> IndexHeader? raise PageFailure {
  let value = @utf8.decode(raw, ignore_bom=false) catch { _ => return None }
  guard value.length() == 4096 else { return None }
  let body = value[64:].to_owned()
  let checksum = sha(body)
  guard valid_manifest_digest(checksum) else {
    raise PageError("Invalid header digest")
  }
  guard value[:64].to_owned() == checksum else { return None }
  // A sealed but semantically invalid header is not an interrupted write.
  let document = page_result(parse_control_json(body))
  guard document is Object(fields) && fields.length() == 8 else {
    raise PageError("Malformed index header")
  }
  let head : IndexHeader = @json.from_json(document) catch {
    _ => raise PageError("Malformed index header")
  }
  ignore(page_result(head.receipt(sha)))
  guard head.slot() == at else {
    raise PageError("MFDI1 revision in the wrong slot")
  }
  Some(head)
}

///|
/// Validate both slots against the storage length and a separately trusted
/// receipt. Never roll back a complete newer header to satisfy an older token.
pub fn IndexHeader::recover(
  raw : Bytes,
  size : Int32,
  expected : String,
  sha : (String) -> String,
) -> Result[IndexHeader, String] {
  guard raw.length() == 8192 && size >= 8192 && size <= 1073741824 else {
    return Err("Invalid index size")
  }
  let slots = (
    decode_index_slot(raw[:4096], 0, sha),
    decode_index_slot(raw[4096:], 4096, sha),
  ) catch {
    PageError(message) => return Err(message)
  }
  let head = match slots {
    (None, None) =>
      return Err("No valid MFDI1 header. Rebuild from a trusted inventory.")
    (Some(a), None) | (None, Some(a)) => a
    (Some(a), Some(b)) => {
      let (older, newer) = if a.revision > b.revision { (b, a) } else { (a, b) }
      // Insertions and deletions can change the count across revisions.
      guard older.revision == newer.revision - 1 &&
        index_page_fits(older.offset, older.length, newer.offset) else {
        return Err("Inconsistent index generations")
      }
      newer
    }
  }
  guard head.receipt(sha) == Ok(expected) else {
    return Err("Stale or untrusted index receipt")
  }
  guard index_page_fits(head.offset, head.length, size) else {
    return Err("Truncated index root")
  }
  Ok(head)
}

///|
/// Hash the ordered MFD1 contents. Cache positions belong to the page seal,
/// independently of the portable root.
pub fn index_page_hash(
  rows : Array[IndexRow],
  level : Int32,
  slot : Int32,
  sha : (String) -> String,
) -> Result[String, String] {
  let children = []
  for row in rows {
    if level == 1 {
      guard row.2 == 0 &&
        row.3 == 0 &&
        row.4 == "" &&
        shard_leaf(row.0, row.1, sha) is Some(leaf) else {
        return Err("Invalid indexed leaf")
      }
      children.push(leaf)
    } else {
      children.push(row.1)
    }
  }
  guard shard_parent(level, slot, children, sha) is Some(root) &&
    valid_manifest_digest(root) else {
    return Err("Invalid indexed branch")
  }
  Ok(root)
}

///|
/// Verify one page read using its parent's authenticated child reference.
/// Callers reading untrusted offsets must bound the read before allocating.
pub fn IndexHeader::decode_page(
  self : IndexHeader,
  page : IndexRow,
  level : Int32,
  slot : Int32,
  raw : Bytes,
  sha : (String) -> String,
) -> Result[Array[IndexRow], String] {
  let (_, hash, offset, length, seal) = page
  let error = "Invalid MFDI1 page at " + offset.to_string()
  guard self.count > 0 &&
    self.count <= 100000 &&
    index_page_fits(self.offset, self.length, 1073741824) &&
    index_page_fits(offset, length, self.offset + self.length) &&
    level >= 1 &&
    level <= self.height() &&
    raw.length() == length &&
    valid_manifest_digest(seal) else {
    return Err(error)
  }
  let text = @utf8.decode(raw, ignore_bom=false) catch {
    _ => return Err(error)
  }
  guard sha(text) == seal else {
    return Err("Damaged MFDI1 page at " + offset.to_string())
  }
  guard parse_control_json(text) is Ok(value) else { return Err(error) }
  let rows : Array[IndexRow] = @json.from_json(value) catch {
    _ => return Err(error)
  }
  let mut width = self.count
  for _ in 1..<level {
    width = (width + 15) / 16
  }
  guard slot >= 0 &&
    slot <= (width - 1) / 16 &&
    rows.length() == (width - slot * 16).min(16) else {
    return Err(error)
  }
  let mut previous = b""
  for row in rows {
    let name = @utf8.encode(row.0)
    guard name.length() <= 4096 && shard_order(previous, name) < 0 else {
      return Err(error)
    }
    previous = name
    if level > 1 &&
      (!index_page_fits(row.2, row.3, offset) || !valid_manifest_digest(row.4)) {
      return Err(error)
    }
  }
  guard (page.0 == "" || rows[rows.length() - 1].0 == page.0) &&
    index_page_hash(rows, level, slot, sha) == Ok(hash) else {
    return Err(error)
  }
  Ok(rows)
}
