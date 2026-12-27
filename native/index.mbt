///|
/// Visit each selected branch once. Immutable sibling offsets still refer to
/// the last committed prefix. New pages may be written before the last file
/// is checked, but no reader can observe them without the new header.
priv struct IndexSelection {
  found : Map[String, String]
  changes : Map[String, String]
  mut changed : Int32
  mut proof : @core.ShardProof?
  mut inspected : Int32
  mut inventory_bytes : Int32
}

///|
async fn DiskIndex::select(
  self : DiskIndex,
  page : PageRow,
  level : Int32,
  slot : Int32,
  names : Array[String],
  query : IndexSelection,
) -> PageRow {
  let rows = self.read(page, level, slot)
  if level == 1 {
    query.inspected += rows.length()
    for row in rows {
      query.inventory_bytes += @core.index_entry_bytes(row.0)
    }
  }
  let limits = rows.map(row => @utf8.encode(row.0))
  let groups : Map[Int32, Array[String]] = Map([])
  let mut changed = false
  for name in names {
    let key = @utf8.encode(name)
    let index = match
      limits.binary_search_by(last => last.lexical_compare(key)) {
      Ok(n) => n
      Err(n) if level > 1 && n < rows.length() => n
      _ => raise Invalid("Unknown shard: " + name)
    }
    if level == 1 {
      let item = rows[index]
      ensure(item.0 == name, "Inconsistent index spelling")
      query.found[name] = item.1
      if query.changes.get(name) is Some(next) && next != item.1 {
        rows[index] = (name, next, 0, 0, "")
        changed = true
        query.changed += 1
      }
      if names.length() == 1 && query.changes.is_empty() {
        query.proof = Some({
          count: self.head.count,
          revision: self.head.revision,
          index: slot * 16 + index,
          siblings: [],
        })
      }
    }
    groups.get_or_init(index, () => []).push(name)
  }
  for branch, paths in groups {
    let original = rows[branch]
    if level > 1 {
      let child = self.select(
        original,
        level - 1,
        slot * 16 + branch,
        paths,
        query,
      )
      if original.2 != child.2 {
        rows[branch] = child
        changed = true
      }
    }
    if names.length() == 1 && query.proof is Some(proof) {
      let siblings = []
      for i, entry in rows {
        if i != branch {
          let hash = if level == 1 {
            @core.shard_leaf(entry.0, entry.1, sha).unwrap()
          } else {
            entry.1
          }
          siblings.push(hash)
        }
      }
      proof.siblings.push(siblings)
    }
  }
  if changed {
    self.append(level, slot, rows)
  } else {
    page
  }
}

///|
async fn DiskIndex::collect(
  self : DiskIndex,
  page : PageRow,
  level : Int32,
  slot : Int32,
  files : Array[(String, String)],
) -> Unit {
  let rows = self.read(page, level, slot)
  for i, entry in rows {
    if level == 1 {
      if files.last() is Some(previous) {
        ensure(
          @utf8.encode(previous.0).lexical_compare(@utf8.encode(entry.0)) < 0,
          "Noncanonical index order",
        )
      }
      files.push((entry.0, entry.1))
    } else {
      self.collect(entry, level - 1, slot * 16 + i, files)
    }
  }
}

///|
async fn DiskIndex::materialize(self : DiskIndex) -> @core.ShardTree {
  let files = []
  self.collect(self.head.page(), self.head.height(), 0, files)
  // The portable receipt authenticates the ordered inventory and revision,
  // not cached byte counts. Derive that metadata again on every full read.
  let mut size = @core.index_base_bytes(self.head.revision)
  for entry in files {
    size += @core.index_entry_bytes(entry.0)
  }
  ensure(size == self.head.json_bytes, "Index portable byte count mismatch")
  let tree = load_tree(files, self.head.revision)
  ensure(
    tree.receipt() == checked_index(self.head.receipt(sha)),
    "Full inventory receipt mismatch",
  )
  tree
}

///|
fn DiskIndex::describe(self : DiskIndex, output : Json) -> Json {
  if output is Object(fields) {
    fields["index"] = {
      "format": "MFDI1",
      "pagesRead": self.reads,
      "pagesWritten": self.writes,
      "bytesRead": Json::number(self.read_bytes.to_double()),
      "bytesWritten": self.written,
      "committedBytes": self.head.offset + self.head.length,
      "portableBytes": self.head.json_bytes,
    }
  }
  output
}

///|
fn DiskIndex::response(
  self : DiskIndex,
  action : String,
  delivery : Delivery,
  selected~ : Bool = false,
  changed~ : Int32 = 0,
  errors~ : Int32 = 0,
  mismatches~ : Array[Json] = [],
  proof~ : @core.ShardProof? = None,
) -> Json raise HostError {
  let value : Json = {
    "ok": errors == 0,
    "action": action,
    "format": "MFD1",
    "count": self.head.count,
    "checkedFiles": delivery.reads,
    "coverage": if selected {
      "selected"
    } else {
      "metadata"
    },
    "checkedBytes": Json::number(delivery.bytes.to_double()),
    "changedFiles": changed,
    "branches": self.writes,
    "revision": self.head.revision,
    "root": self.head.root,
    "receipt": checked_index(self.head.receipt(sha)),
  }
  if value is Object(fields) {
    if errors > 0 {
      fields["errors"] = @json.to_json(errors)
      fields["mismatches"] = Json::array(mismatches)
    } else if proof is Some(p) {
      fields["proof"] = @json.to_json(p)
    }
  }
  self.describe(value)
}

///|
async fn import_inventory(
  dir : String,
  path : String,
  expected : String,
  target : String,
) -> Json {
  let delivery = Delivery::open(dir)
  let tree = read_tree(delivery, path, expected)
  create_index(tree, delivery.state_path(target), delivery)
}

///|
priv enum IndexTask {
  VerifyAll
  Paths(Array[String])
  Prove(String)
  Update(Changes)
  Edit(IndexEdits)
  Export(String)
}

///|
async fn process_index(
  dir : String,
  path : String,
  expected : String,
  task : IndexTask,
) -> Json {
  let delivery = Delivery::open(dir)
  let filename = regular(delivery.state_path(path))
  let write = task is Update(_) || task is Edit(_)
  let file = @fs.open(
    filename,
    mode=if write { ReadWrite } else { ReadOnly },
    create_mode=OpenExisting,
    sync=NoSync,
  )
  defer file.close()
  let index = open_index(file, expected, write)
  let head = index.head
  let changes = Map([])
  let names = match task {
    Edit(plan) => return index.edit(delivery, plan)
    VerifyAll => {
      let tree = index.materialize()
      let output = verify_tree(delivery, tree)
      if output is Object(fields) {
        fields["action"] = "verify-index"
      }
      return index.describe(output)
    }
    Export(output) => {
      let tree = index.materialize()
      install(tree, delivery.state_path(output))
      return index.response("export-index", delivery)
    }
    Paths(items) => items
    Prove(name) => [name]
    Update(plan) => {
      for item in plan.files {
        ensure(
          @core.shard_leaf(item.0, item.1, sha) is Some(_),
          "Invalid change: " + item.0,
        )
        changes[item.0] = item.1
      }
      plan.files.map(item => item.0)
    }
  }
  ensure(
    !names.is_empty() && names.length() <= head.count,
    "Expected a nonempty selection",
  )
  let seen = Map([])
  for name in names {
    ignore(local_parts(name, strict=true))
    ensure(!seen.contains(name), "Duplicate selection: " + name)
    seen[name] = true
  }
  let query : IndexSelection = {
    found: Map([]),
    changes,
    changed: 0,
    proof: None,
    inspected: 0,
    inventory_bytes: @core.index_base_bytes(head.revision),
  }
  let page = index.select(head.page(), head.height(), 0, names, query)
  if query.inspected == head.count {
    ensure(
      query.inventory_bytes == head.json_bytes,
      "Index portable byte count mismatch",
    )
  }
  let mut errors = 0
  let mismatches = []
  for name in names {
    let actual = delivery.hash(name)
    if write {
      ensure(actual == changes[name], "Unapproved file checksum: " + name)
    } else if query.found.get(name) != Some(actual) {
      errors += 1
      if errors <= 32 {
        mismatches.push(({ "path": name, "reason": "checksum" } : Json))
      }
    }
  }
  delivery.finish()
  if write {
    if query.changed > 0 {
      ensure(head.revision < 2147483647, "Revision exhausted")
      let next = head.revision + 1
      let size = head.json_bytes +
        next.to_string().length() -
        head.revision.to_string().length()
      ensure(size <= 33554432, "Portable state exceeds 32 MiB")
      index.commit({
        ..head,
        offset: page.2,
        length: page.3,
        root: page.1,
        seal: page.4,
        revision: next,
        json_bytes: size,
      })
    }
    return index.response(
      "update-index",
      delivery,
      selected=true,
      changed=query.changed,
    )
  }
  let prove = task is Prove(_)
  if prove {
    guard query.proof is Some(proof) &&
      proof.verify(names[0], query.found[names[0]], expected, sha) else {
      raise Invalid("Membership proof mismatch")
    }
  }
  index.response(
    if prove {
      "prove-index"
    } else {
      "verify-index"
    },
    delivery,
    selected=true,
    errors~,
    mismatches~,
    proof=if prove { query.proof } else { None },
  )
}
