///|
/// A table of unique labels for structural tests. Real SHA-256 cross-checks
/// use hashlib and the released binaries in scripts/test_native.py.
fn shard_labels() -> (String) -> String {
  let labels : Map[String, String] = Map([])
  text => {
    if !labels.contains(text) {
      let id = labels.length().to_string()
      labels[text] = "0".repeat(64 - id.length()) + id
    }
    labels[text]
  }
}

///|
test "MFD1 sparse changes regroup once per ancestor and match complete rebuilds" {
  let hash = shard_labels()
  let files = Array::makei(257, i => {
    ((1000 + i).to_string(), hash(i.to_string()))
  })
  let tree = ShardTree::new(files.rev(), hash).unwrap()
  assert_true(tree.entries() == files)
  let original = tree.receipt()
  let old = tree.proof("1000").unwrap()
  let change = [
    ("1000", hash("first")),
    ("1001", hash("second")),
    ("1256", hash("tail")),
    files[12],
  ]
  let report = tree.apply(original, change).unwrap()
  assert_true(
    report.changed == 3 && report.branches == 5 && report.revision == 2,
  )
  let expected = files.copy()
  expected[0] = change[0]
  expected[1] = change[1]
  expected[256] = change[2]
  assert_true(tree.entries() == expected)
  let check = shard_inventory_root(
    expected.map(t => t.0),
    expected.map(t => t.1),
    hash,
  )
  assert_true(check == Some(tree.root()))
  assert_true(tree.receipt() == report.receipt && report.root == tree.root())
  assert_false(old.verify("1000", files[0].1, tree.receipt(), hash))
  for pair in expected {
    let proof = tree.proof(pair.0).unwrap()
    assert_true(proof.verify(pair.0, pair.1, tree.receipt(), hash))
  }
  let again = tree.apply(tree.receipt(), change).unwrap()
  assert_true(
    again.changed == 0 && again.branches == 0 && again.receipt == report.receipt,
  )
  let revert = tree
    .apply(tree.receipt(), [files[0], files[1], files[256]])
    .unwrap()
  assert_true(revert.revision == 3 && original != revert.receipt)
  assert_true(revert.root == ShardTree::new(files, hash).unwrap().root())
  assert_true(tree.apply(original, change) is Err(_))
}

///|
test "MFD1 rejects untrusted edits and preserves the original on late failure" {
  let labels = shard_labels()
  let initial = [("a", labels("before")), ("b", labels("other"))]
  let edit = ("a", labels("after"))
  let mut fail = ""
  fn hash(input : String) -> String {
    if fail != "" && input.has_prefix(fail) {
      ""
    } else {
      labels(input)
    }
  }
  let tree = ShardTree::new(initial, hash).unwrap()
  let token = tree.receipt()
  let root = tree.root()
  assert_true(tree.proof("missing") is None && tree.digest("missing") is None)
  for bad in [[], [edit, edit], [edit, ("x", edit.1)], [("b", "invalid")]] {
    assert_true(tree.apply(token, bad) is Err(_))
  }
  for prefix in ["mfd1/leaf", "mfd1/node", "mfd1/receipt"] {
    fail = prefix
    assert_true(tree.apply(token, [edit]) is Err(_))
    assert_true(
      tree.receipt() == token && tree.root() == root && tree.revision() == 1,
    )
    assert_true(tree.entries() == initial)
    assert_true(ShardTree::new(initial, hash) is Err(_))
  }
  fail = ""
  let snapshot = tree.entries()
  snapshot[0] = edit
  assert_true(tree.digest("a") == Some(initial[0].1))
  assert_true(tree.apply(token, [edit]) is Ok(_))
  assert_true(tree.digest("a") == Some(edit.1))
}

///|
test "MFD1 singleton exhaustion, canonical names and detached proofs" {
  let hash = shard_labels()
  let file = ("样例/🌱.csv", hash("one"))
  for files in [[], [file, file], [("../a", file.1)], [("a", "")]] {
    assert_true(ShardTree::new(files, hash) is Err(_))
  }
  assert_true(ShardTree::new([file], hash, revision=0) is Err(_))
  let tree = ShardTree::new([file], hash, revision=2147483647).unwrap()
  let proof = tree.proof(file.0).unwrap()
  assert_true(proof.siblings == [[]])
  proof.siblings[0].push(file.1)
  assert_true(
    tree.proof(file.0).unwrap().verify(file.0, file.1, tree.receipt(), hash),
  )
  assert_true(tree.apply(tree.receipt(), [file]) is Ok(_))
  assert_true(tree.apply(tree.receipt(), [(file.0, hash("two"))]) is Err(_))
  assert_true(tree.entries() == [file])
}

///|
test "MFD1 hashing callbacks cannot partially commit a nested revision" {
  let hash = shard_labels()
  let mut handle : ShardTree? = None
  let mut checked = false
  fn guarded(text : String) -> String {
    if handle is Some(tree) && !checked {
      checked = true
      if tree.apply(tree.receipt(), [("k", hash("nested"))]) is Ok(_) {
        return ""
      }
    }
    hash(text)
  }
  let tree = ShardTree::new([("k", hash("v1"))], guarded).unwrap()
  handle = Some(tree)
  let update = tree.apply(tree.receipt(), [("k", hash("v2"))]).unwrap()
  assert_true(
    checked && update.revision == 2 && tree.digest("k") == Some(hash("v2")),
  )
  handle = None
}

///|
test "MFD1 single-entry reads follow UTF-8 order across committed updates" {
  let hash = shard_labels()
  let a = ("a", hash("a"))
  let b = ("\uE000", hash("b"))
  let c = ("🌱", hash("c"))
  let tree = ShardTree::new([c, b, a], hash).unwrap()
  assert_true(tree.entry_at(-1) == None)
  assert_true(tree.entry_at(0) == Some(a))
  assert_true(tree.entry_at(1) == Some(b))
  assert_true(tree.entry_at(2) == Some(c))
  assert_true(tree.entry_at(3) == None)
  let first = tree.entries()
  let edit = (b.0, hash("edit"))
  ignore(tree.apply(tree.receipt(), [edit]).unwrap())
  assert_true(tree.entry_at(1) == Some(edit))
  assert_true(first[1] == b)
}

///|
test "MFD1 canonical and unsorted snapshots survive mutation by a hash callback" {
  let hash = shard_labels()
  let a = ("A", hash("0"))
  let b = ("\uE000", hash("1"))
  let c = ("💡", hash("2"))
  let expected = ShardTree::new([a, b, c], hash).unwrap()
  for input in [[a, b, c], [a, c, b]] {
    let tree = ShardTree::new(input, text => {
      input.clear()
      hash(text)
    }).unwrap()
    assert_true(input.is_empty())
    assert_true(tree.receipt() == expected.receipt())
    assert_true(tree.index_of("a") == None)
    for i, entry in [a, b, c] {
      assert_true(tree.index_of(entry.0) == Some(i))
      assert_true(tree.entry_at(i) == Some(entry))
    }
    ignore(tree.apply(tree.receipt(), [(b.0, hash("edit"))]).unwrap())
    assert_true(tree.index_of(b.0) == Some(1))
    assert_true(tree.digest(b.0) == Some(hash("edit")))
  }
  for input in [[a, b, b], [b, a, b]] {
    assert_true(ShardTree::new(input, hash) is Err(_))
  }
}

///|
test "MFD1 packed nodes retain all hex digits and reject uppercase callbacks" {
  let digest = "0123456789abcdef".repeat(4)
  let files = Array::makei(17, i => ((100 + i).to_string(), digest))
  let mut fail = ""
  fn hash(text : String) -> String {
    if fail != "" && text.has_prefix(fail) {
      digest.to_upper()
    } else {
      digest
    }
  }
  let tree = ShardTree::new(files, hash).unwrap()
  assert_true(tree.root() == digest)
  for level in tree.levels {
    assert_true(
      level
      .iter()
      .all(node => node.length() == 32 && @hex.encode(node) == digest),
    )
  }
  let proof = tree.proof("100").unwrap()
  assert_true(proof.siblings == [Array::make(15, digest), [digest]])
  for prefix in ["mfd1/leaf", "mfd1/node", "mfd1/receipt"] {
    fail = prefix
    assert_true(ShardTree::new(files, hash) is Err(_))
    assert_true(tree.apply(tree.receipt(), [("100", "e".repeat(64))]) is Err(_))
    assert_true(tree.entries() == files && tree.revision() == 1)
  }
}

///|
test "MFD1 rejects a noncanonical digest at any code unit" {
  let hex = "0123456789abcdef".repeat(4)
  assert_true(valid_manifest_digest(hex))
  for i in 0..<64 {
    for bad in ["/", ":", "A", "F", "g", "０", "\u0000"] {
      let text = hex[:i].to_owned() + bad + hex[i + 1:].to_owned()
      assert_false(valid_manifest_digest(text))
    }
  }
  assert_false(valid_manifest_digest("0".repeat(62) + "🚍"))
}
