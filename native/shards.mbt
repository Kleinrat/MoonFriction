///|
#derive(@json.FromJson, ToJson)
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
    ignore(local_parts(entry.0, strict=true))
  }
  match @core.ShardTree::new(files, sha, revision~) {
    Ok(tree) => tree
    Err(message) => raise Invalid(message)
  }
}

///|
async fn read_tree(
  delivery : Delivery,
  path : String,
  expected : String,
) -> @core.ShardTree {
  let input = read_json(delivery.state_path(path), maximum=33554432)
  shape(input, ["format", "revision", "files"], "Portable inventory")
  let state : State = @json.from_json(input)
  ensure(state.format == "MFD1-json-v1", "Unexpected inventory format")
  let tree = load_tree(state.files, state.revision)
  ensure(tree.receipt() == expected, "Stale or untrusted receipt")
  ensure(tree.entries() == state.files, "Noncanonical path order")
  tree
}

///|
async fn save_tree(tree : @core.ShardTree, path : String) -> Unit {
  let state : State = {
    format: "MFD1-json-v1",
    revision: tree.revision(),
    files: tree.entries(),
  }
  install(@json.to_json(state).stringify() + "\n", path)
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
  let files = delivery.full_scan(delivery.inventory())
  let tree = load_tree(files, 1)
  delivery.finish()
  save_tree(tree, target)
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
  let found = Map([])
  let selected = paths is Some(_)
  let items = if paths is Some(file) {
    let names : Array[String] = @json.from_json(
      read_json(file, maximum=16777216),
    )
    ensure(
      !names.is_empty() && names.length() <= tree.count(),
      "Expected a nonempty selection",
    )
    let targets = []
    for name in names {
      guard tree.digest(name) is Some(expected) else {
        raise Invalid("Unknown shard: " + name)
      }
      ensure(!found.contains(name), "Duplicate selection: " + name)
      found[name] = true
      targets.push((name, expected))
    }
    targets
  } else {
    for name in delivery.inventory() {
      found[name] = true
    }
    tree.entries()
  }
  let mut errors = 0
  let mismatches = []
  fn mismatch(name : String, reason : String) -> Unit {
    errors += 1
    if mismatches.length() < 32 {
      let value : Json = { "path": name, "reason": reason }
      mismatches.push(value)
    }
  }
  let present = [ for item in items if found.contains(item.0) => item.0 ]
  let actual = if selected {
    // Selected directories are lazily indexed on first use.
    let results = []
    for name in present {
      results.push((name, delivery.hash(name)))
    }
    results
  } else {
    delivery.full_scan(present)
  }
  let mut cursor = 0
  for item in items {
    if !found.contains(item.0) {
      mismatch(item.0, "missing")
    } else {
      if actual[cursor] != item {
        mismatch(item.0, "checksum")
      }
      cursor += 1
    }
  }
  // Keep the same UTF-8 byte order as the MFD1 inventory before
  // truncating the diagnostic sample. String order differs for non-BMP names.
  let others = [
    for name in found.keys() if tree.digest(name) is None => {
      (@utf8.encode(name), name)
    }
  ]
  others.sort_by((a, b) => a.0.lexical_compare(b.0))
  for entry in others {
    mismatch(entry.1, "unexpected")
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
  save_tree(tree, target)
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
  let delivery = Delivery::open(directory(file))
  let physical = @path.Path(file).basename().to_owned()
  let hash = delivery.hash(physical)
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
