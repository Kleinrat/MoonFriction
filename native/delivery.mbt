///|
#borrow(handle)
extern "C" fn single_link(handle : @types.Fd) -> Bool = "mf_single_link"

///|
/// The same SHA-256 provider handles the text in MFD1 nodes and file bytes.
/// No subprocess, filesystem utility or network service is involved.
fn sha(text : String) -> String {
  let digest = @sha256.Digest::new()
  for byte in @utf8.encode(text) {
    digest.write(byte)
  }
  digest.check_sum()
}

///|
priv struct Stamp {
  kind : @fs.FileKind
  size : Int64
  changed : @fs.Timestamp
  modified : @fs.Timestamp
}

///|
async fn stamp(file : String) -> Stamp {
  let kind = @fs.kind(file, follow_symlink=false)
  ensure(
    kind == Regular || kind == Directory,
    "Rejected link or special file: " + file,
  )
  let size = if kind == Regular { @fs.file_size(file) } else { 0L }
  {
    kind,
    size,
    changed: @fs.ctime(file, follow_symlink=false),
    modified: @fs.mtime(file, follow_symlink=false),
  }
}

///|
fn Stamp::matches(self : Stamp, other : Stamp) -> Bool {
  self.kind == other.kind &&
  self.size == other.size &&
  self.changed.equal(other.changed) &&
  self.modified.equal(other.modified)
}

///|
/// Directory watches keep their absolute paths. File watches share the exact
/// relative names already held by the inventory or the trusted selection.
#valtype
priv struct Watch {
  name : String
  original : Stamp
}

///|
priv struct Delivery {
  base : String
  directories : Array[Watch]
  mut files : Array[Watch]
  contents : Map[String, Map[String, Bool]]
  mut bytes : Int64
  mut reads : Int32
}

///|
async fn Delivery::open(root : String) -> Delivery {
  ensure(
    @fs.kind(root, follow_symlink=false) == Directory,
    "Expected a delivery directory without symlinks",
  )
  let base = @fs.realpath(root)
  { base, directories: [], files: [], contents: Map([]), bytes: 0L, reads: 0, }
}

///|
async fn Delivery::list(self : Delivery, dir : String) -> Map[String, Bool] {
  guard self.contents.get(dir) is None else { return self.contents[dir] }
  let status = stamp(dir)
  ensure(
    status.kind == Directory && inside(self.base, @fs.realpath(dir)),
    "Expected a contained directory: " + dir,
  )
  ensure(self.directories.length() < 100000, "Over 100000 directories")
  self.directories.push({ name: dir, original: status, })
  let listing = Map([])
  let folder = @fs.opendir(dir)
  defer folder.close()
  while folder.next(include_hidden=true) is Some(entry) {
    let name = entry.name
    ensure(!listing.contains(name), "Duplicate filename: " + name)
    ensure(listing.length() < 100000, "Directory has over 100000 entries")
    listing[name] = true
  }
  self.contents[dir] = listing
  listing
}

///|
async fn Delivery::inventory(self : Delivery, visit : (String) -> Unit) -> Unit {
  let mut count = 0
  let todo = [(self.base, "")]
  while todo.pop() is Some((dir, prefix)) {
    for part, _ in self.list(dir) {
      let name = prefix + part
      let full = joined(dir, part)
      ensure(
        component_ok(part) && @core.safe_resource_path(name),
        "Invalid shard name: " + name,
      )
      let kind = @fs.kind(full, follow_symlink=false)
      if kind == Directory {
        todo.push((full, name + "/"))
      } else {
        ensure(kind == Regular, "Rejected link or special file: " + name)
        count += 1
        ensure(count <= 100000, "At most 100000 files per portable state")
        visit(name)
      }
    }
    // A full scan will open only the exact names visited here. Keep the
    // directory stamp for the final check, but release its entry table.
    self.contents.remove(dir)
  }
}

///|
async fn Delivery::hash(self : Delivery, name : String) -> String {
  // A selection does not go through inventory. Check the spelling of
  // every component against its real directory before opening the file.
  let parts = local_parts(name, strict=true)
  let mut full = self.base
  for part in parts {
    let listing = self.list(full)
    ensure(
      listing.contains(part),
      "Unknown or differently spelled shard: " + name,
    )
    full = joined(full, part)
  }
  self.hash_into(name, full, None)
}

///|
async fn Delivery::hash_into(
  self : Delivery,
  name : String,
  full : String,
  scratch : FixedArray[Byte]?,
) -> String {
  let status = stamp(full)
  ensure(
    status.kind == Regular && inside(self.base, @fs.realpath(full)),
    "Expected a contained file: " + name,
  )
  self.files.push({ name, original: status, })
  let file = @fs.open(full, mode=ReadOnly)
  defer file.close()
  ensure(
    file.kind() == Regular && file.size() == status.size,
    "Input changed while opening: " + name,
  )
  ensure(single_link(file.fd()), "Expected a single-link file: " + name)
  let buffer = match scratch {
    Some(buffer) => buffer
    None => {
      let size = if status.size < 1L {
        1L
      } else if status.size > 65536L {
        65536L
      } else {
        status.size
      }
      FixedArray::make(size.to_int(), b'\x00')
    }
  }
  let digest = @sha256.Digest::new()
  let view = buffer.mut_view()
  let mut read = 0L
  while file.read_into(view) is n && n > 0 {
    read += n.to_int64()
    ensure(read <= status.size, "Length changed: " + name)
    for byte in buffer[:n] {
      digest.write(byte)
    }
  }
  ensure(
    read == status.size &&
    single_link(file.fd()) &&
    file.mtime().equal(status.modified) &&
    file.ctime().equal(status.changed),
    "Changed during read: " + name,
  )
  self.bytes += read
  self.reads += 1
  digest.check_sum()
}

///|
/// Each nonempty path must have been visited by inventory on this delivery.
/// Build passes those paths directly. Full verification passes only exact
/// matches in the tree. Neither mode needs the directory listings again.
async fn Delivery::full_scan(
  self : Delivery,
  count : Int32,
  path_at : (Int32) -> String?,
  accept : (Int32, String, String) -> Unit,
) -> Unit {
  // A worker claims its own slot before any await. No worker writes another
  // slot, and any failure cancels the group before we can return partial data.
  self.files = Array(capacity=count)
  let mut next = 0
  @async.with_task_group(group => {
    for _ in 0..<count.min(8) {
      group.spawn_bg(() => {
        let buffer = FixedArray::make(65536, b'\x00')
        while next < count {
          let index = next
          next += 1
          if path_at(index) is Some(name) {
            let full = joined(self.base, name)
            accept(index, name, self.hash_into(name, full, Some(buffer)))
          }
        }
      })
    }
  })
}

///|
async fn Delivery::finish(self : Delivery) -> Unit {
  self.contents.clear()
  // Workers claim each watch synchronously, after all readers have joined.
  let mut next = 0
  let dirs = self.directories.length()
  let count = dirs + self.files.length()
  @async.with_task_group(group => {
    for _ in 0..<count.min(8) {
      group.spawn_bg(() => {
        while next < count {
          let index = next
          next += 1
          let dir = index < dirs
          let watch = if dir {
            self.directories[index]
          } else {
            self.files[index - dirs]
          }
          let full = if dir {
            watch.name
          } else {
            joined(self.base, watch.name)
          }
          ensure(
            watch.original.matches(stamp(full)),
            "Changed during scan: " + full,
          )
        }
      })
    }
  })
  self.files = []
  self.directories.clear()
}

///|
/// Refuse to store metadata under the delivery. Resolve the parent before
/// appending the final, untrusted component.
async fn Delivery::state_path(self : Delivery, path : String) -> String {
  let folder = @fs.realpath(directory(path))
  let name = @path.Path(path).basename().to_owned()
  ensure(
    component_ok(name) &&
    !path.has_suffix("/") &&
    !path.has_suffix("\\") &&
    !inside(self.base, folder),
    "Choose a state file outside the delivery: " + path,
  )
  joined(folder, name)
}

///|
/// Install only completed snapshots. Each writer owns a separate temporary
/// sibling directory. Existing revisions are read-only, even on failure.
async fn install(tree : @core.ShardTree, target : String) -> Unit {
  let folder = directory(target)
  guard @env.rand(16) is Some(random) else {
    raise Invalid("Cannot allocate temporary name")
  }
  let suffix = random.to_array().map(x => x.to_string()).join("-")
  let temporary = joined(folder, ".mfd-" + suffix)
  @fs.mkdir(temporary, permission=0o700, allow_existing=false)
  defer @fs.remove(temporary, recursive=true, allow_missing=true)
  let file = joined(temporary, "sealed.json")
  write_state(tree, file)
  @fs.rename(file, target, replace=false)
}

///|
/// True when the JSON string writer adds no escape to `name`: every UTF-16
/// code unit avoids quote, backslash and the control range. The JSON escaper
/// with `escape_slash=false` uses the same code-unit test.
fn plain_state_name(name : String) -> Bool {
  for i in 0..<name.length() {
    let code = name.code_unit_at(i)
    if code == '"' || code == '\\' || code < ' ' {
      return false
    }
  }
  true
}

///|
/// Write the quoted JSON form of one path, including both outer quotes, and
/// return the number of code units written. The common path needs no escape,
/// so the quoted form is the name itself and no intermediate JSON value or
/// copied string is allocated. Anything else uses the standard escaper.
fn write_state_name(pending : StringBuilder, name : String) -> Int32 {
  if plain_state_name(name) {
    pending.write_char('"')
    pending.write_string(name)
    pending.write_char('"')
    name.length() + 2
  } else {
    let encoded = Json::string(name).stringify()
    pending.write_string(encoded)
    encoded.length()
  }
}

///|
/// Sync the private file once after the final batch and close it before rename.
/// Bound JSON materialization by one batch plus the longest encoded entry.
async fn write_state(tree : @core.ShardTree, path : String) -> Unit {
  let file = @fs.open(
    path,
    mode=WriteOnly,
    create_mode=CreateNew,
    sync=NoSync,
    permission=0o600,
  )
  defer file.close()
  let pending = StringBuilder(capacity=33792)
  let mut size = 0
  let mut units = 0
  async fn flush() -> Unit {
    let chunk = @utf8.encode(pending.to_string())
    size += chunk.length()
    ensure(size <= 33554432, "State exceeds 32 MiB")
    file.write(chunk)
    pending.reset(keep_capacity=true)
    units = 0
  }
  pending.write_string("{\"format\":\"MFD1-json-v1\",\"revision\":")
  pending.write_string(tree.revision().to_string())
  pending.write_string(",\"files\":[")
  for i in 0..<tree.count() {
    let (name, digest) = tree.entry_at(i).unwrap()
    if i == 0 {
      pending.write_char('[')
    } else {
      pending.write_string(",[")
    }
    // ShardTree already checked every digest is 64 lowercase hex digits.
    // Only the filename needs JSON escaping. The helper emits the
    // quoted name and reports its code-unit count.
    let written = write_state_name(pending, name)
    pending.write_string(",\"")
    pending.write_string(digest)
    pending.write_string("\"]")
    units += written + digest.length() + 6
    if units >= 32768 {
      flush()
    }
  }
  pending.write_string("]}\n")
  flush()
  file.sync()
}
