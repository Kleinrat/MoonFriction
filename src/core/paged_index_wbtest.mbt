///|
/// The in-memory test device counts page requests separately from headers.
/// Write-through sync failures model a lost acknowledgement. shard_labels
/// supplies unique structural test labels, not a cryptographic primitive.
priv struct PageDevice {
  data : Array[Byte]
  events : Array[String]
  mut reads : Int32
  mut stop : String
  mut short_read : Bool
}

///|
fn PageDevice::new() -> PageDevice {
  { data: [], events: [], reads: 0, stop: "", short_read: false, }
}

///|
fn PageDevice::store(self : PageDevice) -> PageStore {
  PageStore::new(
    () => Ok(self.data.length()),
    (offset, size) => {
      guard offset >= 0 && offset <= self.data.length() - size else {
        return Err("read beyond device")
      }
      if offset >= 8192 {
        self.reads += 1
      }
      let n = if self.short_read { size - 1 } else { size }
      Ok(Bytes::from_array(self.data[offset:offset + n]))
    },
    (offset, bytes) => {
      let op = if offset < 8192 { "header" } else { "page" }
      self.events.push(op)
      let n = if self.stop == op { 32 } else { bytes.length() }
      while self.data.length() < offset + n {
        self.data.push(0)
      }
      for i in 0..<n {
        self.data[offset + i] = bytes[i]
      }
      if n == bytes.length() {
        Ok(())
      } else {
        Err("partial write")
      }
    },
    () => {
      let op = if self.events.last() == Some("header") {
        "commit"
      } else {
        "flush"
      }
      self.events.push(op)
      if self.stop == op {
        Err("sync failed")
      } else {
        Ok(())
      }
    },
  )
}

///|
test "MFDI1 sparse page writes match the in-memory tree across a revision width change" {
  let sha = shard_labels()
  let files = Array::makei(257, i => {
    ("分区/\{1000 + i}.csv", sha(i.to_string()))
  })
  let tree = ShardTree::new(files, sha, revision=9).unwrap()
  let device = PageDevice::new()
  let store = device.store()
  let base = tree.receipt()
  let index = PagedIndex::create(store, tree, sha).unwrap()
  assert_true(PagedIndex::create(store, tree, sha) is Err(_))
  let stale = PagedIndex::open(device.store(), base, sha).unwrap()
  let batch = [
    (files[0].0, sha("first")),
    (files[1].0, sha("next")),
    (files[256].0, sha("last")),
  ]
  let expected = tree.apply(base, batch).unwrap()
  device.reads = 0
  device.events.clear()
  let report = index.apply(base, batch).unwrap()
  assert_true(report == expected)
  assert_eq(report.revision, 10)
  assert_eq(report.branches, 5)
  assert_eq(device.reads, 5)
  assert_true(
    device.events ==
    ["page", "page", "page", "page", "page", "flush", "header", "commit"],
  )
  assert_true(index.receipt() == tree.receipt())
  assert_true(stale.apply(base, batch) is Err(_))
  assert_true(stale.materialize() is Err(_))
  assert_true(PagedIndex::open(store, base, sha) is Err(_))
  let fresh = PagedIndex::open(store, report.receipt, sha).unwrap()
  device.reads = 0
  assert_true(fresh.digest(files[0].0) == Ok(batch[0].1))
  assert_eq(device.reads, 3)
  assert_true(fresh.materialize().unwrap().entries() == tree.entries())
  device.events.clear()
  let no_change = fresh.apply(report.receipt, batch).unwrap()
  assert_eq(no_change.changed, 0)
  assert_eq(no_change.branches, 0)
  assert_true(device.events.is_empty())
}

///|
test "MFDI1 page failures, torn headers and ambiguous final sync recover with trusted tokens" {
  for stop in ["page", "flush", "header", "commit"] {
    let sha = shard_labels()
    let base_file = ("样例/🌱.csv", sha("old"))
    let tree = ShardTree::new([base_file], sha).unwrap()
    let base = tree.receipt()
    let device = PageDevice::new()
    let store = device.store()
    let index = PagedIndex::create(store, tree, sha).unwrap()
    let edit = [(base_file.0, sha("new"))]
    let next = tree.apply(base, edit).unwrap()
    device.stop = stop
    assert_true(index.apply(base, edit) is Err(_))
    assert_eq(index.receipt(), base)
    device.stop = ""
    if stop == "commit" {
      // The complete header reached this device before it reported failure.
      assert_true(PagedIndex::open(store, base, sha) is Err(_))
      assert_true(index.digest(base_file.0) is Err(_))
    } else {
      assert_true(PagedIndex::open(store, next.receipt, sha) is Err(_))
      let old = PagedIndex::open(store, base, sha).unwrap()
      assert_true(old.digest(base_file.0) == Ok(base_file.1))
      assert_true(old.apply(base, edit).unwrap() == next)
    }
    let reopened = PagedIndex::open(store, next.receipt, sha).unwrap()
    assert_true(reopened.materialize().unwrap().entries() == edit)
    // With a complete newest header, truncation cannot select an older root.
    ignore(device.data.pop())
    assert_true(PagedIndex::open(store, base, sha) is Err(_))
    assert_true(PagedIndex::open(store, next.receipt, sha) is Err(_))
  }
}

///|
test "MFDI1 path checks are local and a full scan rejects damaged siblings" {
  let sha = shard_labels()
  let files = Array::makei(17, i => ((100 + i).to_string(), sha(i.to_string())))
  let tree = ShardTree::new(files, sha).unwrap()
  let device = PageDevice::new()
  let store = device.store()
  let token = PagedIndex::create(store, tree, sha).unwrap().receipt()
  device.data[8192] = 0
  let index = PagedIndex::open(store, token, sha).unwrap()
  assert_true(index.digest(files[16].0) == Ok(files[16].1))
  assert_true(index.digest(files[0].0) is Err(_))
  assert_true(index.materialize() is Err(_))
  assert_true(index.apply(token, [files[0]]) is Err(_))
  device.short_read = true
  assert_true(PagedIndex::open(store, token, sha) is Err(_))
  device.short_read = false
  ignore(device.data.pop())
  assert_true(PagedIndex::open(store, token, sha) is Err(_))
}

///|
test "MFDI1 rejects invalid plans, stale receipts, bad digests and reentrant access" {
  let sha = shard_labels()
  let files = [("a", sha("x")), ("b", sha("y"))]
  let tree = ShardTree::new(files, sha).unwrap()
  let device = PageDevice::new()
  let store = device.store()
  let token = tree.receipt()
  let mut check = false
  let mut rejected = false
  fn callback(text : String) -> String {
    if check {
      check = false
      rejected = PagedIndex::open(store, token, sha) is Err(_)
    }
    sha(text)
  }
  let index = PagedIndex::create(store, tree, callback).unwrap()
  check = true
  assert_true(index.digest("a") == Ok(files[0].1))
  assert_true(rejected)
  assert_true(index.digest("missing") is Err(_))
  device.events.clear()
  for
    bad in [[], [files[0], files[0]], [("a", "invalid")], [("bad", files[0].1)]] {
    assert_true(index.apply(token, bad) is Err(_))
  }
  assert_true(index.apply(sha("stale"), files) is Err(_))
  assert_true(device.events.is_empty())
  assert_true(PagedIndex::open(store, token, _ => "") is Err(_))
  assert_true(
    PagedIndex::create(PageDevice::new().store(), tree, _ => "") is Err(_),
  )
  assert_true(index.materialize().unwrap().entries() == files)
}

///|
test "MFDI1 load accepts adjacent revisions with different counts, rejects gaps and overlapping roots" {
  let sha = shard_labels()
  let files = [("a", sha("x")), ("b", sha("y"))]
  let tree = ShardTree::new(files, sha, revision=3).unwrap()
  let device = PageDevice::new()
  let store = device.store()
  let index = PagedIndex::create(store, tree, sha).unwrap()
  let old = index.head
  let token = index.apply(tree.receipt(), [("b", sha("new"))]).unwrap().receipt
  let next = index.head
  for
    previous in [
      { ..old, count: 1, },
      { ..old, revision: 1, },
      { ..old, length: old.length + 1, },
    ] {
    let first = previous.encode(sha).unwrap()
    let second = next.encode(sha).unwrap()
    let raw = Bytes::makei(8192, i => {
      if i < 4096 {
        first[i]
      } else {
        second[i - 4096]
      }
    })
    let result = IndexHeader::recover(raw, device.data.length(), token, sha)
    assert_true((result is Ok(_)) == (previous.count == 1))
  }
}
