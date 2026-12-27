///|
/// An in-memory prefix captured by DeliveryMonitor::anchor. Safe to reuse
/// across several scenarios with the same policy and exact input prefix.
struct DeliveryAnchor {
  state : DeliveryMonitor
}

///|
/// Parent and derived log positions at the fork. Tail checksums detect
/// accidental changes only. Retain both checkpoint strings for an audit.
#derive(Eq, ToJson, @json.FromJson)
pub(all) struct DeliveryRevisionReceipt {
  parent_length : Int32
  parent_tail : Int32
  prior : DeliveryPoint
  correction : DeliveryPoint
  reused : Int32
  restored : Int32
  replayed : Int32
  branch_tail : Int32
}

///|
/// Reports start at the inserted revision and include every subsequent batch.
/// The derived monitor is standalone and never writes to the parent's store.
pub struct DeliveryRevision {
  monitor : DeliveryMonitor
  receipt : DeliveryRevisionReceipt
  reports : Array[DeliveryReport]
}

///|
/// Copy the mutable indexes, including each reverse bucket. Log strings, row
/// contents, evidence and history samples are private immutable values once
/// committed. Public reads return detached arrays. No store crosses a fork.
fn DeliveryMonitor::branch_copy(self : DeliveryMonitor) -> DeliveryMonitor {
  {
    ..self,
    widths: { ..self.widths, },
    rows: self.rows.copy(),
    counts: self.counts.copy(),
    links: self.links.copy(),
    children: self.children.map((_, members) => members.copy()),
    original: self.original.copy(),
    active: self.active.copy(),
    seen: self.seen.copy(),
    history: self.history.copy(),
    frames: self.frames.copy(),
    store: None,
    writing: false,
  }
}

///|
/// Capture the current committed prefix. Prefer the last original revision
/// of the period to be corrected, or any earlier point in this series.
pub fn DeliveryMonitor::anchor(self : DeliveryMonitor) -> DeliveryAnchor {
  { state: self.branch_copy(), }
}

///|
/// Read an original delta by zero-based log position. Deserializing from the
/// committed frame gives the caller independent keys, groups and values.
pub fn DeliveryMonitor::batch_at(
  self : DeliveryMonitor,
  index : Int32,
) -> Result[DeliveryBatch, String] {
  if index < 0 || index >= self.frames.length() {
    return Err("Invalid delivery position \{index}")
  }
  let frame : DeliveryFrame = @json.from_json(@json.parse(self.frames[index])) catch {
    _ => return Err("Malformed delivery frame \{index}")
  }
  Ok(frame.record.batch)
}

///|
/// Insert the next revision of an existing period after its final batch,
/// leaving the original log intact. Later deltas are unchanged and must still
/// be legal. An earlier anchor avoids reconstructing its committed prefix.
/// Cancellation is polled at batch boundaries, never during a commit.
pub fn DeliveryMonitor::revise(
  self : DeliveryMonitor,
  correction : DeliveryBatch,
  anchor? : DeliveryAnchor,
  cancelled~ : () -> Bool = () => false,
) -> Result[DeliveryRevision, String] {
  if self.writing {
    return Err("Reentrant delivery write")
  }
  let n = self.frames.length()
  if n == 2147483647 || correction.revision <= 0 {
    return Err("Invalid delivery correction")
  }
  let correction = correction.detached()
  fn stop() -> Bool {
    self.writing = true
    let requested = cancelled()
    self.writing = false
    requested
  }
  if stop() {
    return Err("Delivery revision cancelled")
  }
  let branch = match anchor {
    Some(pin) => {
      let base = pin.state
      if base.policy != self.policy ||
        base.frames.length() > n ||
        (base.latest is Some(p) && p.period > correction.period) {
        return Err("Incompatible delivery anchor")
      }
      // A matching count or a rolling checksum alone cannot prove ancestry.
      for i, raw in base.frames {
        if self.frames[i] != raw {
          return Err("Different delivery prefix at frame \{i}")
        }
      }
      base.branch_copy()
    }
    None => {
      let p = self.policy
      match
        DeliveryMonitor::new(
          window=p.window,
          min_history=p.min_history,
          min_drop=p.min_drop,
          mad_multiplier=p.mad_multiplier,
          stable_keys=p.stable_keys,
        ) {
        Ok(empty) => empty
        Err(e) => return Err(e)
      }
    }
  }
  let reused = branch.frames.length()
  let reports = []
  let mut prior : DeliveryPoint? = None
  let mut split = n
  // The sentinel also supports correcting the most recent period. Decode
  // each original batch at most once, including the first batch after the cut.
  for i in reused..<=n {
    if stop() {
      return Err("Delivery revision cancelled")
    }
    let original = if i < n {
      match self.batch_at(i) {
        Ok(batch) => Some(batch)
        Err(e) => return Err(e)
      }
    } else {
      None
    }
    if prior is None &&
      (
        original is None ||
        (original is Some(b) && b.period > correction.period)
      ) {
      guard branch.latest is Some(point) && point.period == correction.period else {
        return Err("Unknown delivery period \{correction.period}")
      }
      prior = Some(point)
      split = i
      match branch.apply(correction) {
        Ok(report) => reports.push(report)
        Err(e) => return Err("Correction: \{e}")
      }
      if stop() {
        return Err("Delivery revision cancelled")
      }
    }
    if original is Some(batch) {
      match branch.apply(batch) {
        Ok(report) => if prior is Some(_) { reports.push(report) }
        Err(e) =>
          return Err(
            "Original frame \{i} (period \{batch.period}, revision \{batch.revision}): \{e}",
          )
      }
    }
  }
  guard prior is Some(point) else { return Err("Missing correction") }
  let receipt : DeliveryRevisionReceipt = {
    parent_length: n,
    parent_tail: self.tail,
    prior: point,
    correction: { period: correction.period, revision: correction.revision, },
    reused,
    restored: split - reused,
    replayed: n - split,
    branch_tail: branch.tail,
  }
  Ok({ monitor: branch, receipt, reports, })
}

///|
/// Check two validated logs against the requested delta and receipt. The
/// original prefix must match exactly. Each later batch must have identical
/// operations in the same order, even though its frame chain was regenerated.
/// This checks content, not author identity or actual run-time work.
pub fn DeliveryMonitor::verify_revision(
  self : DeliveryMonitor,
  branch : DeliveryMonitor,
  correction : DeliveryBatch,
  receipt : DeliveryRevisionReceipt,
) -> Result[Unit, String] {
  let n = self.frames.length()
  if self.policy != branch.policy ||
    n != receipt.parent_length ||
    self.tail != receipt.parent_tail ||
    branch.tail != receipt.branch_tail ||
    branch.frames.length() - 1 != n ||
    receipt.replayed < 0 ||
    receipt.replayed >= n {
    return Err("Mismatched delivery logs")
  }
  let split = n - receipt.replayed
  if receipt.reused < 0 ||
    receipt.reused > split ||
    receipt.restored != split - receipt.reused ||
    correction.revision <= 0 ||
    receipt.correction.period != correction.period ||
    receipt.correction.revision != correction.revision ||
    receipt.prior.period != correction.period ||
    receipt.prior.revision != correction.revision - 1 {
    return Err("Mismatched revision metadata")
  }
  for i in 0..<split {
    if self.frames[i] != branch.frames[i] {
      return Err("Different delivery prefix at frame \{i}")
    }
  }
  guard branch.batch_at(split) is Ok(inserted) && inserted == correction else {
    return Err("Mismatched correction at frame \{split}")
  }
  for i in split..<n {
    guard self.batch_at(i) is Ok(a) && branch.batch_at(i + 1) is Ok(b) && a == b else {
      return Err("Different delivery suffix at frame \{i}")
    }
  }
  Ok(())
}
