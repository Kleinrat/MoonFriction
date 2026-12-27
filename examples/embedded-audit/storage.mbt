///|
fn sha(text : String) -> String {
  let hash = @sha256.Digest::new()
  for byte in @utf8.encode(text) {
    hash.write(byte)
  }
  hash.check_sum()
}

///|
/// Tiny in-process host for exercising the public persistence contract. Only
/// successful syncs survive a simulated restart. The two byte arrays model a
/// write cache and durable bytes, not a production storage implementation.
fn check_storage() -> Json raise {
  let mut cache : Array[Byte] = []
  let mut durable : Array[Byte] = []
  let mut interrupt = false
  let store = @core.PageStore::new(
    () => Ok(cache.length()),
    (offset, size) => {
      if offset < 0 || size < 0 || offset > cache.length() - size {
        return Err("short read")
      }
      Ok(Bytes::from_array(cache[offset:offset + size]))
    },
    (offset, bytes) => {
      if offset < 0 || offset > 0x7fffffff - bytes.length() {
        return Err("invalid write")
      }
      while cache.length() < offset + bytes.length() {
        cache.push(0)
      }
      for i, b in bytes {
        cache[offset + i] = b
      }
      Ok(())
    },
    () => {
      if interrupt {
        interrupt = false
        return Err("injected sync failure")
      }
      durable = cache.copy()
      Ok(())
    },
  )
  let orders_file = ("orders.csv", sha(orders))
  let change = ("products.csv", sha(corrected))
  let initial = value(
    @core.ShardTree::new([orders_file, ("products.csv", sha(products))], sha),
  )
  let rebuilt = value(
    @core.ShardTree::new([orders_file, change], sha, revision=2),
  )
  let base = initial.receipt()
  let expected = rebuilt.receipt()
  let index = value(@core.PagedIndex::create(store, initial, sha))
  interrupt = true
  let failed = index.apply(base, [change])
  guard failed is Err(_) && !interrupt && cache != durable else {
    fail("expected a failed sync with pending writes")
  }
  cache = durable.copy()
  let recovered = value(@core.PagedIndex::open(store, base, sha))
  guard value(recovered.digest(change.0)) == sha(products) &&
    @core.PagedIndex::open(store, expected, sha) is Err(_) else {
    fail("an uncommitted change survived restart")
  }
  let update = value(recovered.apply(base, [change]))
  cache = durable.copy()
  let current = value(@core.PagedIndex::open(store, expected, sha))
  let tree = value(current.materialize())
  guard update.changed == 1 &&
    update.receipt == expected &&
    tree.entries() == rebuilt.entries() &&
    tree.receipt() == expected &&
    @core.PagedIndex::open(store, base, sha) is Err(_) else {
    fail("committed bytes or receipt differ from a full rebuild")
  }
  { "recovered": base, "committed": update.receipt, "changed": update.changed }
}
