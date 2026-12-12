///|
/// One append-only stream. append(expected_length, frame) must compare length
/// and append atomically. On Err the stream must be unchanged.
pub(all) struct DeliveryStore {
  read : () -> Result[Array[String], String]
  append : (Int32, String) -> Result[Unit, String]
}

///|
pub fn DeliveryStore::memory() -> DeliveryStore {
  let entries = []
  {
    read: () => Ok(entries.copy()),
    append: (expected, frame) => {
      if entries.length() != expected {
        return Err("Stale delivery writer")
      }
      entries.push(frame)
      Ok(())
    },
  }
}

///|
#derive(ToJson, @json.FromJson)
priv struct DeliveryRecord {
  version : Int32
  policy : DeliveryPolicy
  sequence : Int32
  previous : Int32
  batch : DeliveryBatch
}

///|
#derive(ToJson, @json.FromJson)
priv struct DeliveryFrame {
  record : DeliveryRecord
  checksum : Int32
}

///|
#derive(ToJson, @json.FromJson)
priv struct DeliveryArchive {
  version : Int32
  policy : DeliveryPolicy
  frames : Array[String]
  tail : Int32
}

///|
/// Deterministic rolling checksum for accidental corruption, not authentication.
fn delivery_checksum(text : String, initial~ : Int32 = 1) -> Int32 {
  let mut hash = initial
  for i in 0..<text.length() {
    hash = hash * 65599 + text.code_unit_at(i).to_int()
  }
  hash
}

///|
fn DeliveryBatch::detached(self : DeliveryBatch) -> DeliveryBatch {
  let changes : Array[DeliveryChange] = self.changes.map(op => {
    match op {
      Put(row) => Put(row.detached())
      Delete(key) => Delete(key.copy())
      Link(child, key) => Link(child.copy(), key.copy())
      Unlink(child) => Unlink(child.copy())
    }
  })
  { ..self, changes, }
}

///|
/// Commits one validated delta. All recoverable errors precede index mutation.
pub fn DeliveryMonitor::apply(
  self : DeliveryMonitor,
  batch : DeliveryBatch,
) -> Result[DeliveryReport, String] {
  if self.writing {
    return Err("Reentrant delivery write")
  }
  let widths = match self.validate_batch(batch) {
    Ok(w) => w
    Err(e) => return Err(e)
  }
  let batch = batch.detached()
  let record : DeliveryRecord = {
    version: 1,
    policy: self.policy,
    sequence: self.frames.length(),
    previous: self.tail,
    batch,
  }
  let checksum = delivery_checksum(@json.to_json(record).stringify())
  let entry : DeliveryFrame = { record, checksum, }
  let frame = @json.to_json(entry).stringify()
  if self.store is Some(store) {
    self.writing = true
    let result = (store.append)(record.sequence, frame)
    self.writing = false
    if result is Err(e) {
      return Err(e)
    }
  }
  self.tail = checksum
  self.frames.push(frame)
  self.widths = widths
  Ok(self.commit_batch(batch))
}

///|
/// Sequential commits. On failure, earlier successful batches remain committed.
pub fn DeliveryMonitor::apply_many(
  self : DeliveryMonitor,
  batches : Array[DeliveryBatch],
) -> Result[Array[DeliveryReport], String] {
  let reports = []
  for i, batch in batches {
    match self.apply(batch) {
      Ok(r) => reports.push(r)
      Err(e) => return Err("Batch \{i}: \{e}")
    }
  }
  Ok(reports)
}

///|
/// Canonical versioned replay archive. Contains data values as well as keys.
pub fn DeliveryMonitor::checkpoint(self : DeliveryMonitor) -> String {
  let archive : DeliveryArchive = {
    version: 1,
    policy: self.policy,
    frames: self.frames,
    tail: self.tail,
  }
  let body = @json.to_json(archive).stringify()
  @json.to_json((body, delivery_checksum(body))).stringify()
}

///|
/// Always replay into an unexposed monitor. No counters, outcomes, or indexes
/// are trusted on disk, and replay never appends to the host store.
fn DeliveryMonitor::replay(
  self : DeliveryMonitor,
  frames : Array[String],
) -> Result[Unit, String] {
  for i, raw in frames {
    let frame : DeliveryFrame = @json.from_json(@json.parse(raw)) catch {
      _ => return Err("Malformed delivery frame \{i}")
    }
    let r = frame.record
    if r.version != 1 ||
      r.policy != self.policy ||
      r.sequence != i ||
      r.previous != self.tail ||
      @json.to_json(frame).stringify() != raw ||
      delivery_checksum(@json.to_json(r).stringify()) != frame.checksum {
      return Err("Inconsistent delivery frame \{i}")
    }
    match self.validate_batch(r.batch) {
      Ok(widths) => self.widths = widths
      Err(e) => return Err("Invalid delivery frame \{i}: \{e}")
    }
    self.frames.push(raw)
    self.tail = frame.checksum
    self.commit_batch(r.batch) |> ignore
  }
  Ok(())
}

///|
/// Restore a standalone monitor from exactly the bytes returned by checkpoint.
pub fn DeliveryMonitor::restore(
  text : String,
) -> Result[DeliveryMonitor, String] {
  let pair : (String, Int32) = @json.from_json(@json.parse(text)) catch {
    _ => return Err("Malformed delivery checkpoint")
  }
  if @json.to_json(pair).stringify() != text ||
    delivery_checksum(pair.0) != pair.1 {
    return Err("Invalid delivery checkpoint checksum")
  }
  let archive : DeliveryArchive = @json.from_json(@json.parse(pair.0)) catch {
    _ => return Err("Malformed delivery archive")
  }
  if archive.version != 1 || @json.to_json(archive).stringify() != pair.0 {
    return Err("Unsupported delivery archive")
  }
  let p = archive.policy
  let monitor = match
    DeliveryMonitor::new(
      window=p.window,
      min_history=p.min_history,
      min_drop=p.min_drop,
      mad_multiplier=p.mad_multiplier,
      stable_keys=p.stable_keys,
    ) {
    Ok(m) => m
    Err(e) => return Err(e)
  }
  if monitor.replay(archive.frames) is Err(e) {
    return Err(e)
  }
  if monitor.tail != archive.tail {
    return Err("Inconsistent delivery tail")
  }
  Ok(monitor)
}

///|
/// Open a store and attach it after validating its complete committed prefix.
pub fn DeliveryMonitor::open(
  store : DeliveryStore,
  window~ : Int32 = 7,
  min_history~ : Int32 = 3,
  min_drop~ : Int32 = 1,
  mad_multiplier~ : Int32 = 3,
  stable_keys~ : Bool = true,
) -> Result[DeliveryMonitor, String] {
  let monitor = match
    DeliveryMonitor::new(
      window~,
      min_history~,
      min_drop~,
      mad_multiplier~,
      stable_keys~,
    ) {
    Ok(m) => m
    Err(e) => return Err(e)
  }
  let frames = match (store.read)() {
    Ok(raw) => raw
    Err(e) => return Err(e)
  }
  if monitor.replay(frames) is Err(e) {
    return Err(e)
  }
  monitor.store = Some(store)
  Ok(monitor)
}
