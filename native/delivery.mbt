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
priv struct Delivery {
  base : String
  watched : Map[String, Stamp]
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
  { base, watched: Map([]), contents: Map([]), bytes: 0L, reads: 0, }
}

///|
async fn Delivery::list(self : Delivery, dir : String) -> Map[String, Bool] {
  guard self.contents.get(dir) is None else { return self.contents[dir] }
  let status = stamp(dir)
  ensure(
    status.kind == Directory && inside(self.base, @fs.realpath(dir)),
    "Expected a contained directory: " + dir,
  )
  ensure(self.contents.length() < 100000, "Over 100000 directories")
  self.watched[dir] = status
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
async fn Delivery::inventory(self : Delivery) -> Array[String] {
  let paths = []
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
        paths.push(name)
        ensure(
          paths.length() <= 100000,
          "At most 100000 files per portable state",
        )
      }
    }
  }
  paths
}

///|
async fn Delivery::hash(self : Delivery, name : String) -> String {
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
  let status = stamp(full)
  ensure(
    status.kind == Regular && inside(self.base, @fs.realpath(full)),
    "Expected a contained file: " + name,
  )
  self.watched[full] = status
  let file = @fs.open(full, mode=ReadOnly)
  defer file.close()
  ensure(
    file.kind() == Regular && file.size() == status.size,
    "Input changed while opening: " + name,
  )
  ensure(single_link(file.fd()), "Expected a single-link file: " + name)
  let digest = @sha256.Digest::new()
  let mut read = 0L
  while file.read() is Some(chunk) {
    read += chunk.length().to_int64()
    ensure(read <= status.size, "Length changed: " + name)
    for byte in chunk {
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
/// Full scans have already recorded the directories. Bound outstanding I/O
/// while preserving input order for deterministic mismatch samples.
async fn Delivery::full_scan(
  self : Delivery,
  paths : Array[String],
) -> Array[(String, String)] {
  @async.all(
    [
      for name in paths => () => (name, self.hash(name))
    ],
    max_concurrency=8,
  )
}

///|
async fn Delivery::finish(self : Delivery) -> Unit {
  ignore(
    @async.all(
      [
        for name, original in self.watched => {
          () => {
            ensure(
              original.matches(stamp(name)),
              "Changed during scan: " + name,
            )
          }
        }
      ],
      max_concurrency=8,
    ),
  )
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
async fn install(state : String, target : String) -> Unit {
  ensure(@utf8.encode(state).length() <= 33554432, "State exceeds 32 MiB")
  let folder = directory(target)
  guard @env.rand(16) is Some(random) else {
    raise Invalid("Cannot allocate temporary name")
  }
  let suffix = random.to_array().map(x => x.to_string()).join("-")
  let temporary = joined(folder, ".mfd-" + suffix)
  @fs.mkdir(temporary, permission=0o700, allow_existing=false)
  defer @fs.remove(temporary, recursive=true, allow_missing=true)
  let file = joined(temporary, "sealed.json")
  @fs.write_text(
    file,
    state,
    create_mode=CreateNew,
    sync=Full,
    permission=0o600,
  )
  @fs.rename(file, target, replace=false)
}
