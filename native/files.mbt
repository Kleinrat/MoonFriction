///|
fn joined(base : String, name : String) -> String {
  @path.Path(base).join(@path.Path(name)).to_string()
}

///|
fn directory(file : String) -> String {
  let folder = @path.Path(file).dirname().to_string()
  if folder == "" {
    "."
  } else {
    folder
  }
}

///|
fn component_ok(part : String) -> Bool {
  if part == "" ||
    part == "." ||
    part == ".." ||
    part.contains("\\") ||
    part.contains("/") ||
    part.iter().any(c => c < ' ' || c == '\u007f') {
    return false
  }
  if @path.sep != '\\' {
    return true
  }
  if part.has_suffix(" ") ||
    part.has_suffix(".") ||
    part.iter().any(c => "<>:\"|?*".contains(c.to_string())) {
    return false
  }
  let device = part
    .split(".")
    .next()
    .unwrap()
    .to_owned()
    .to_lower()
    .trim_end()
    .to_owned()
  if ["con", "prn", "aux", "nul", "conin$", "conout$"].contains(device) {
    return false
  }
  !(device.length() == 4 &&
  (device.has_prefix("com") || device.has_prefix("lpt")) &&
  "0123456789¹²³".contains(device[3:].to_owned()))
}

///|
fn local_parts(
  relative : String,
  strict~ : Bool,
  v1~ : Bool = false,
) -> Array[String] raise HostError {
  ensure(
    if v1 {
      @core.local_v1_resource_path(relative)
    } else {
      @core.safe_resource_path(relative)
    },
    "Unsafe relative path: " + relative,
  )
  let names = []
  for part in relative.split("/") {
    if !strict && (part == "" || part == ".") {
      continue
    }
    let name = part.to_owned()
    ensure(component_ok(name), "Invalid filename in " + relative)
    names.push(name)
  }
  ensure(!names.is_empty(), "Empty path")
  names
}

///|
/// Read only regular local files. Parent components are checked individually
/// so a directory symlink cannot make the final file appear harmless.
async fn contained(
  base : String,
  relative : String,
  bindings~ : Map[String, String] = Map([]),
  v1~ : Bool = false,
) -> String {
  // Recheck the actual locator even when an explicit binding supplied it.
  let name = bindings.get(relative).unwrap_or(relative)
  let parts = local_parts(name, strict=false, v1~)
  let mut full = base
  for i, name in parts {
    full = joined(full, name)
    let kind = @fs.kind(full, follow_symlink=false)
    ensure(
      if i + 1 == parts.length() {
        kind == Regular
      } else {
        kind == Directory
      },
      "Expected contained regular file without symlinks: " + relative,
    )
  }
  let real = @fs.realpath(full)
  ensure(inside(base, real, v1~), "Path escapes allowed directory: " + relative)
  real
}

///|
fn inside(
  root : String,
  file : String,
  v1~ : Bool = false,
) -> Bool raise HostError {
  let base = @path.Path(root)
  let path = @path.Path(file)
  let relative = path.relative(base~) catch {
    _ => raise Invalid("Cannot compare local paths")
  }
  let first = relative.to_string().split(@path.sep.to_string()).next()
  if relative.is_absolute() || first == Some("..") {
    return false
  }
  // Also check canonical names (e.g. Windows short aliases). Restore the
  // leading ./ so a legal POSIX name like ./events:2024.csv remains local.
  !v1 ||
  @core.local_v1_resource_path("./" + portable_path(relative.to_string()))
}

///|
async fn read_bytes(path : String, maximum : Int32) -> Bytes {
  ensure(
    @fs.kind(path, follow_symlink=false) == Regular,
    "Expected regular file: " + path,
  )
  let file = @fs.open(path, mode=ReadOnly)
  defer file.close()
  let size = file.size()
  ensure(
    file.kind() == Regular && size <= maximum.to_int64(),
    "Input limit exceeded: " + path,
  )
  let before = file.mtime()
  let bytes = file.read_exactly(size.to_int())
  ensure(
    file.size() == size &&
    file.mtime().equal(before) &&
    @fs.mtime(path, follow_symlink=false).equal(before),
    "File changed while reading: " + path,
  )
  bytes
}

///|
fn decode(
  bytes : Bytes,
  path : String,
  strip_bom~ : Bool = true,
) -> String raise HostError {
  @utf8.decode(bytes, ignore_bom=strip_bom) catch {
    _ => raise Invalid("Expected UTF-8: " + path)
  }
}

///|
async fn read_json(path : String, maximum~ : Int32 = 1048576) -> Json {
  parse_strict(decode(read_bytes(path, maximum), path), path)
}
