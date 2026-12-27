///|
#derive(@json.FromJson)
priv struct State {
  format : String
  revision : Int32
  files : Array[(String, String)]
}

///|
#derive(@json.FromJson)
priv struct Changes {
  base : String
  files : Array[(String, String)]
}

///|
fn load_tree(
  files : Array[(String, String)],
  revision : Int32,
) -> @core.ShardTree raise HostError {
  ensure(files.length() <= 100000, "At most 100000 files per portable state")
  for entry in files {
    // ShardTree::new checks every path against the canonical MFD1 rules.
    // Only host-specific restrictions remain here. On POSIX they reduce
    // to control characters, so no component arrays need to be built.
    if @path.sep == '\\' {
      ignore(local_parts(entry.0, strict=true))
    } else {
      let path = entry.0
      for i in 0..<path.length() {
        let c = path.code_unit_at(i)
        if c < 32 || c == 127 {
          raise Invalid("Invalid filename in " + path)
        }
      }
    }
  }
  match @core.ShardTree::new(files, sha, revision~) {
    Ok(tree) => tree
    Err(message) => raise Invalid(message)
  }
}

///|
fn parse_state(text : String, path : String) -> State raise {
  let input = parse_strict(text, path)
  shape(input, ["format", "revision", "files"], "Portable inventory")
  let state : State = @json.from_json(input)
  ensure(state.format == "MFD1-json-v1", "Unexpected inventory format")
  state
}

///|
/// Read a single unescaped pair in the writer's compact syntax. Consume both
/// JSON delimiters and all 64 digest characters before mutating the batch.
/// A non-match falls back to strict JSON from the start of this pair.
fn read_plain_pair(
  body : BytesView,
  start : Int32,
  files : Array[(String, String)],
) -> Int32? raise {
  guard body[start:].has_prefix(b"[\"") else { return None }
  let name = start + 2
  let mut i = name
  while i < body.length() && body[i] != b'"' {
    if body[i] < b' ' || body[i] == b'\\' {
      return None
    }
    i += 1
  }
  let digest = i + 3
  let end = digest + 64
  guard end + 2 <= body.length() &&
    body[i:].has_prefix(b"\",\"") &&
    body[end:].has_prefix(b"\"]") else {
    return None
  }
  for j in digest..<end {
    let b = body[j]
    if !((b >= b'0' && b <= b'9') || (b >= b'a' && b <= b'f')) {
      return None
    }
  }
  let next = end + 2
  if next < body.length() && (body[next] != b',' || next + 1 == body.length()) {
    return None
  }
  let key = @utf8.decode(body[name:i], ignore_bom=false) catch {
    _ => return None
  }
  let hash = @utf8.decode(body[digest:end], ignore_bom=false)
  files.push((key, hash))
  Some(next + 1)
}

///|
/// Start at a known pair boundary. Delimiters are structural only outside
/// strings. In particular, the valid path "],[" is not a pair separator.
/// The strict decoder below handles all syntax, escape and UTF-8 checks.
fn state_batch_end(body : BytesView, start : Int32) -> Int32 {
  let limit = start + 65536
  if limit >= body.length() {
    return body.length()
  }
  let mut quoted = false
  let mut pos = start
  while pos < body.length() {
    let c = body[pos]
    if quoted && c == b'\\' {
      pos += 2
      continue
    }
    if c == b'"' {
      quoted = !quoted
    } else if !quoted && c == b']' && pos >= limit {
      let mut i = pos + 1
      while i < body.length() && body[i] is (b' ' | b'\n' | b'\r' | b'\t') {
        i += 1
      }
      // Leave a trailing comma for the JSON decoder to reject.
      if i + 1 < body.length() && body[i] == b',' {
        return i
      }
    }
    pos += 1
  }
  body.length()
}

///|
/// A valid state has exactly one outer array. Its property names and scalar
/// metadata cannot contain literal brackets. Replace its contents with
/// nothing and validate that envelope before decoding the pairs in batches.
/// Unusual padding outside this bounded window takes the strict general path.
fn decode_state(bytes : Bytes, path : String) -> State raise {
  let n = bytes.length()
  guard n > 65536 &&
    bytes[:4096].find(b"[") is Some(left) &&
    bytes[n - 4096:].rev_find(b"]") is Some(offset) else {
    return parse_state(decode(bytes, path), path)
  }
  let right = n - 4096 + offset
  let header = bytes[:left + 1].to_owned() + bytes[right:].to_owned()
  let state = parse_state(decode(header, path), path)
  let body = bytes[left + 1:right]
  let mut start = 0
  while start < body.length() {
    if read_plain_pair(body, start, state.files) is Some(next) {
      ensure(
        state.files.length() <= 100000,
        "At most 100000 files per portable state",
      )
      start = next
      continue
    }
    let end = state_batch_end(body, start)
    let text = decode(body[start:end].to_owned(), path, strip_bom=false)
    let batch : Array[(String, String)] = @json.from_json(
      parse_strict("[" + text + "]", path),
    )
    ensure(!batch.is_empty(), path + ": Expected a file after the comma")
    ensure(
      state.files.length() + batch.length() <= 100000,
      "At most 100000 files per portable state",
    )
    state.files.append(batch)
    start = end + 1
  }
  state
}

///|
async fn read_tree(
  delivery : Delivery,
  path : String,
  expected : String,
) -> @core.ShardTree {
  let source = delivery.state_path(path)
  let state = decode_state(read_bytes(source, 33554432), source)
  let tree = load_tree(state.files, state.revision)
  ensure(tree.receipt() == expected, "Stale or untrusted receipt")
  for i, entry in state.files {
    ensure(tree.entry_at(i) == Some(entry), "Noncanonical path order")
  }
  tree
}

///|
fn branch_count(count : Int32) -> Int32 {
  let mut total = 0
  let mut width = count
  while width >= 1 {
    width = (width - 1) / 16 + 1
    total += width
    if width == 1 {
      break
    }
  }
  total
}

///|
fn report(
  action : String,
  delivery : Delivery,
  tree : @core.ShardTree,
  count : Int32,
  changed~ : Int32 = 0,
  branches~ : Int32 = 0,
  errors~ : Int32 = 0,
  mismatches~ : Array[Json] = [],
  proof~ : @core.ShardProof? = None,
  selected~ : Bool = false,
) -> Json {
  let full = action == "build" || (action == "verify" && !selected)
  let result : Map[String, Json] = {
    "ok": @json.to_json(errors == 0),
    "action": @json.to_json(action),
    "format": "MFD1",
    "coverage": if full {
      "full"
    } else {
      "selected"
    },
    "count": @json.to_json(count),
    "checkedFiles": @json.to_json(delivery.reads),
    "checkedBytes": @json.to_json(delivery.bytes.to_double()),
    "branches": @json.to_json(branches),
    "changedFiles": @json.to_json(changed),
    "revision": @json.to_json(tree.revision()),
    "root": @json.to_json(tree.root()),
    "receipt": @json.to_json(tree.receipt()),
  }
  if errors > 0 {
    result["errors"] = @json.to_json(errors)
    result["mismatches"] = @json.to_json(mismatches)
  } else if proof is Some(value) {
    result["proof"] = @json.to_json(value)
  }
  @json.to_json(result)
}

///|
async fn build_inventory(dir : String, path : String) -> Json {
  let delivery = Delivery::open(dir)
  let target = delivery.state_path(path)
  let files = []
  delivery.inventory(name => files.push((name, "")))
  delivery.full_scan(files.length(), i => Some(files[i].0), (i, name, hash) => {
    files[i] = (name, hash)
  })
  let tree = load_tree(files, 1)
  delivery.finish()
  install(tree, target)
  report(
    "build",
    delivery,
    tree,
    files.length(),
    branches=branch_count(files.length()),
  )
}

///|
async fn verify_inventory(
  dir : String,
  path : String,
  expected : String,
  paths? : String,
) -> Json {
  let delivery = Delivery::open(dir)
  let tree = read_tree(delivery, path, expected)
  verify_tree(delivery, tree, paths?)
}

///|
async fn verify_tree(
  delivery : Delivery,
  tree : @core.ShardTree,
  paths? : String,
) -> Json {
  let selected = paths is Some(_)
  let mut errors = 0
  let mismatches = []
  fn mismatch(name : String, reason : String) -> Unit {
    errors += 1
    if mismatches.length() < 32 {
      let value : Json = { "path": name, "reason": reason }
      mismatches.push(value)
    }
  }
  if paths is Some(file) {
    // Verify caller order without indexing unrelated directories. Reject an
    // invalid selection in full before reading the first file.
    let names : Array[String] = @json.from_json(
      read_json(file, maximum=16777216),
    )
    ensure(
      !names.is_empty() && names.length() <= tree.count(),
      "Expected a nonempty selection",
    )
    let seen = Map([], capacity=names.length())
    for name in names {
      ensure(tree.index_of(name) is Some(_), "Unknown shard: " + name)
      ensure(!seen.contains(name), "Duplicate selection: " + name)
      seen[name] = true
    }
    for name in names {
      if tree.digest(name) != Some(delivery.hash(name)) {
        mismatch(name, "checksum")
      }
    }
  } else {
    // One byte per *expected* path. No second path map or retained copy of
    // every digest. Report only after the workers join, in canonical order.
    let flags = FixedArray::make(tree.count(), b'\x00')
    let mut unexpected = 0
    let extras : Array[(Bytes, String)] = []
    delivery.inventory(name => {
      if tree.index_of(name) is Some(slot) {
        flags[slot] = b'\x01'
      } else {
        unexpected += 1
        // Retain the first 32 extras in byte order regardless of discovery order.
        let key = @utf8.encode(name)
        let pos = extras.binary_search_by(entry => entry.0.lexical_compare(key))
        if pos is Err(i) && i < 32 {
          extras.insert(i, (key, name))
          if extras.length() > 32 {
            ignore(extras.pop())
          }
        }
      }
    })
    delivery.full_scan(
      tree.count(),
      i => {
        if flags[i] == b'\x00' {
          None
        } else {
          Some(tree.entry_at(i).unwrap().0)
        }
      },
      (i, _, hash) => {
        if tree.entry_at(i).unwrap().1 != hash {
          flags[i] = b'\x02'
        }
      },
    )
    for i in 0..<tree.count() {
      if flags[i] != b'\x01' {
        let reason = if flags[i] == b'\x00' { "missing" } else { "checksum" }
        mismatch(tree.entry_at(i).unwrap().0, reason)
      }
    }
    for entry in extras {
      mismatch(entry.1, "unexpected")
    }
    errors += unexpected - extras.length()
  }
  delivery.finish()
  report(
    "verify",
    delivery,
    tree,
    tree.count(),
    selected~,
    errors~,
    mismatches~,
    branches=branch_count(tree.count()),
  )
}

///|
async fn update_inventory(
  dir : String,
  path : String,
  changes : String,
  output : String,
) -> Json {
  let delivery = Delivery::open(dir)
  let target = delivery.state_path(output)
  let raw = read_json(changes, maximum=16777216)
  shape(raw, ["base", "files"], "Trusted change list")
  let plan : Changes = @json.from_json(raw)
  let tree = read_tree(delivery, path, plan.base)
  let result = match tree.apply(plan.base, plan.files) {
    Ok(result) => result
    Err(message) => raise Invalid(message)
  }
  // All changes are private to this process until every named file matches.
  for entry in plan.files {
    ensure(
      delivery.hash(entry.0) == entry.1,
      "Unapproved file checksum: " + entry.0,
    )
  }
  delivery.finish()
  install(tree, target)
  report(
    "update",
    delivery,
    tree,
    tree.count(),
    changed=result.changed,
    branches=result.branches,
  )
}

///|
async fn prove_inventory(
  dir : String,
  path : String,
  expected : String,
  name : String,
) -> Json {
  let delivery = Delivery::open(dir)
  let tree = read_tree(delivery, path, expected)
  guard tree.proof(name) is Some(proof) else {
    raise Invalid("Unknown shard: " + name)
  }
  let actual = delivery.hash(name)
  delivery.finish()
  let bad = tree.digest(name) != Some(actual)
  let mismatches : Array[Json] = [{ "path": name, "reason": "checksum" }]
  report(
    "prove",
    delivery,
    tree,
    proof.count,
    proof=Some(proof),
    branches=proof.siblings.length(),
    errors=if bad { 1 } else { 0 },
    mismatches~,
  )
}

///|
async fn check_membership(
  file : String,
  path : String,
  expected : String,
  name : String,
) -> Json {
  ignore(local_parts(name, strict=true))
  guard read_json(path, maximum=65536) is Object(obj) &&
    obj.get("proof") is Some(input) else {
    raise Invalid("Expected a membership proof")
  }
  shape(input, ["count", "revision", "index", "siblings"], "Membership proof")
  let proof : @core.ShardProof = @json.from_json(input)
  ensure(
    !file.has_suffix("/") && (@path.sep != '\\' || !file.has_suffix("\\")),
    "Expected a file without a trailing separator",
  )
  let delivery = Delivery::open(directory(file))
  let physical = @path.Path(file).basename().to_owned()
  // The proof binds a relative inventory name, but the caller may have
  // copied the physical file elsewhere. A POSIX basename containing a colon
  // need not be a URI. Retain spelling, containment and regular-file checks.
  ensure(
    component_ok(physical) && delivery.list(delivery.base).contains(physical),
    "Unknown or differently spelled file: " + physical,
  )
  let hash = delivery.hash_into(physical, joined(delivery.base, physical), None)
  delivery.finish()
  ensure(
    proof.verify(name, hash, expected, sha),
    "Invalid membership proof: " + name,
  )
  {
    "ok": true,
    "action": "check-proof",
    "coverage": "selected",
    "path": name,
    "receipt": expected,
    "hash": hash,
  }
}

///|
async fn shards(args : ArrayView[String]) -> Json {
  match args {
    ["index", dir, path, "--expect", expected, "--out", output] =>
      import_inventory(dir, path, expected, output)
    ["export-index", dir, path, "--expect", expected, "--out", output] =>
      process_index(dir, path, expected, Export(output))
    ["verify-index", dir, path, "--expect", expected] =>
      process_index(dir, path, expected, VerifyAll)
    ["verify-index", dir, path, "--expect", expected, "--paths", names] =>
      process_index(
        dir,
        path,
        expected,
        Paths(@json.from_json(read_json(names, maximum=16777216))),
      )
    ["prove-index", dir, path, "--expect", expected, "--path", name] =>
      process_index(dir, path, expected, Prove(name))
    ["edit-index", dir, path, "--trusted-changes", changes] => {
      let raw = read_json(changes, maximum=16777216)
      shape(
        raw,
        ["base", "files", "add", "remove", "rename"],
        "Trusted edit plan",
      )
      let plan : IndexEdits = @json.from_json(raw)
      process_index(dir, path, plan.base, Edit(plan))
    }
    ["update-index", dir, path, "--trusted-changes", changes] => {
      let raw = read_json(changes, maximum=16777216)
      shape(raw, ["base", "files"], "Trusted change list")
      let plan : Changes = @json.from_json(raw)
      process_index(dir, path, plan.base, Update(plan))
    }
    ["build", dir, path] => build_inventory(dir, path)
    ["verify", dir, path, "--expect", expected] =>
      verify_inventory(dir, path, expected)
    ["verify", dir, path, "--expect", expected, "--paths", paths] =>
      verify_inventory(dir, path, expected, paths~)
    ["update", dir, path, "--trusted-changes", changes, "--out", target] =>
      update_inventory(dir, path, changes, target)
    ["prove", dir, path, "--expect", expected, "--path", name] =>
      prove_inventory(dir, path, expected, name)
    ["check-proof", file, path, "--expect", expected, "--path", name] =>
      check_membership(file, path, expected, name)
    _ => raise Invalid(command_help())
  }
}
