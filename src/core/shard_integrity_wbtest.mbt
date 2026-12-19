///|
test "MFD1 singleton proof matches the independent SHA-256 vector" {
  let content = "4b68ab3847feda7d6c62c1fbcbeebfa35eab7351ed5e78f4ddadea5df64b8015"
  let leaf = "8e789b7079e6cd816127446301d8922bfeba4bb8b9dde5978266100e572bc5bb"
  let root = "ef2d8e5b80a354d1239743660d2eb2709b80e0505bf6325b88691ae479854fbf"
  let receipt = "d2b1585dcf5b933ce6121cdee89a3720b4584b72f2e51dc879ea697531b41945"
  fn vector(text : String) -> String {
    if text == "mfd1/leaf/\{content}/a.csv" {
      leaf
    } else if text == "mfd1/node/1/0/\{leaf}" {
      root
    } else if text == "mfd1/receipt/1/1/\{root}" {
      receipt
    } else {
      ""
    }
  }
  let proof : ShardProof = { count: 1, revision: 1, index: 0, siblings: [[]], }
  assert_true(proof.verify("a.csv", content, receipt, vector))
  assert_false(proof.verify("b.csv", content, receipt, vector))
  assert_false(proof.verify("a.csv", content, root, vector))
  for
    bad in [
      { ..proof, index: -1, },
      { ..proof, index: 1, },
      { ..proof, count: 2, },
      { ..proof, revision: 2, },
      { ..proof, siblings: [], },
      { ..proof, siblings: [[], []], },
      { ..proof, siblings: [[content]], },
    ] {
    assert_false(bad.verify("a.csv", content, receipt, vector))
  }
}

///|
test "MFD1 canonical inputs exclude aliases and malformed nodes" {
  let digest = "4b68ab3847feda7d6c62c1fbcbeebfa35eab7351ed5e78f4ddadea5df64b8015"
  let hash = _ => digest
  for path in ["", "./a", "a//b", "a/./b", "../a", "/abs", "http://x", "a\\b"] {
    assert_true(shard_leaf(path, digest, hash) is None)
  }
  assert_true(shard_leaf("样本/数据.csv", digest, hash) is Some(_))
  assert_true(shard_leaf("a", "invalid", hash) is None)
  assert_true(shard_parent(1, 0, [], hash) is None)
  assert_true(shard_parent(1, 0, Array::make(17, digest), hash) is None)
  assert_true(shard_parent(9, 0, [digest], hash) is None)
  assert_true(shard_parent(1, -1, [digest], hash) is None)
  assert_true(shard_receipt(0, 1, digest, hash) is None)
  assert_true(shard_receipt(1, 0, digest, hash) is None)
}

///|
test "the same MFD1 inventory is stable under permutations and rejects duplicates" {
  let a = "4b68ab3847feda7d6c62c1fbcbeebfa35eab7351ed5e78f4ddadea5df64b8015"
  let b = "8e789b7079e6cd816127446301d8922bfeba4bb8b9dde5978266100e572bc5bb"
  let root = "ef2d8e5b80a354d1239743660d2eb2709b80e0505bf6325b88691ae479854fbf"
  let bmp = "\u{E010}longer"
  let emoji = "💡"
  fn probe(text : String) -> String {
    if text == "mfd1/leaf/\{a}/\{bmp}" {
      a
    } else if text == "mfd1/leaf/\{b}/\{emoji}" {
      b
    } else if text == "mfd1/node/1/0/\{a}\{b}" {
      root
    } else {
      ""
    }
  }
  assert_true(shard_inventory_root([emoji, bmp], [b, a], probe) == Some(root))
  assert_true(shard_inventory_root([bmp, emoji], [a, b], probe) == Some(root))
  assert_true(shard_inventory_root([emoji, emoji], [b, b], probe) is None)
  assert_true(shard_inventory_root([emoji], [], probe) is None)
  assert_true(shard_inventory_root([], [], probe) is None)
  assert_true(shard_inventory_root(["../x"], [a], probe) is None)
  assert_true(shard_inventory_root(["file"], [a], _ => "bad") is None)
}
