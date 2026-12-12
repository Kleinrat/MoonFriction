///|
/// Primary rows use exact text. Each key, group and payload has a fixed width.
#derive(Eq, ToJson, @json.FromJson)
pub(all) struct DeliveryRow {
  key : Array[String]
  group : Array[String]
  values : Array[String]
}

///|
/// Upsert/delete one primary row or upsert/delete one child's foreign key.
#derive(Eq, ToJson, @json.FromJson)
pub(all) enum DeliveryChange {
  Put(DeliveryRow)
  Delete(Array[String])
  Link(Array[String], Array[String])
  Unlink(Array[String])
}

///|
/// A revision is a delta from the immediately preceding committed state.
#derive(Eq, ToJson, @json.FromJson)
pub(all) struct DeliveryBatch {
  period : Int32
  revision : Int32
  changes : Array[DeliveryChange]
}

///|
#derive(Eq, ToJson, @json.FromJson)
pub(all) struct DeliveryPoint {
  period : Int32
  revision : Int32
}

///|
/// Identity is (kind, key) for row/link findings and (kind, group) for volume.
/// An empty group on a volume drop denotes the table total.
#derive(ToJson, @json.FromJson)
pub(all) struct DeliveryEvidence {
  kind : String
  transition : String
  key : Array[String]
  group : Array[String]
  target : Array[String]
  volume : VolumeFinding?
  first_seen : DeliveryPoint
  previous : DeliveryPoint?
}

///|
#derive(ToJson)
pub(all) struct DeliveryReport {
  period : Int32
  revision : Int32
  status : String
  baseline : Array[DeliveryPoint]
  sample : VolumeSample
  volume : VolumeReview
  added : Int32
  removed : Int32
  updated : Int32
  moved : Int32
  checked_rows : Int32
  checked_links : Int32
  open_count : Int32
  evidence : Array[DeliveryEvidence]
}

///|
#derive(Eq, ToJson, @json.FromJson)
priv struct DeliveryPolicy {
  window : Int32
  min_history : Int32
  min_drop : Int32
  mad_multiplier : Int32
  stable_keys : Bool
}

///|
#derive(ToJson, @json.FromJson)
priv struct DeliveryWidths {
  mut key : Int32
  mut child : Int32
  mut group : Int32
  mut values : Int32
}

///|
/// One series of comparable periods with one primary table and one child table.
pub struct DeliveryMonitor {
  priv policy : DeliveryPolicy
  priv mut widths : DeliveryWidths
  priv rows : Map[Array[String], DeliveryRow]
  priv counts : Map[Array[String], Int32]
  priv links : Map[Array[String], Array[String]]
  priv children : Map[Array[String], Map[Array[String], Bool]]
  // Only keys touched since the last accepted period need a before image.
  priv mut original : Map[Array[String], Array[String]?]
  priv mut active : Map[(String, Array[String]), DeliveryEvidence]
  priv seen : Map[(String, Array[String]), DeliveryPoint]
  priv history : Array[(DeliveryPoint, VolumeSample)]
  priv mut latest : DeliveryPoint?
  priv mut candidate : VolumeSample?
  priv frames : Array[String]
  priv mut tail : Int32
  priv mut store : DeliveryStore?
  priv mut writing : Bool
}

///|
/// Start a series. For a two-period window, also set min_history=2.
pub fn DeliveryMonitor::new(
  window~ : Int32 = 7,
  min_history~ : Int32 = 3,
  min_drop~ : Int32 = 1,
  mad_multiplier~ : Int32 = 3,
  stable_keys~ : Bool = true,
) -> Result[DeliveryMonitor, String] {
  if window > 64 ||
    min_history < 2 ||
    min_history > window ||
    min_drop < 1 ||
    mad_multiplier < 0 ||
    mad_multiplier > 100 {
    return Err("Invalid delivery window or thresholds")
  }
  Ok({
    policy: { window, min_history, min_drop, mad_multiplier, stable_keys, },
    widths: { key: 0, child: 0, group: 0, values: -1, },
    rows: {},
    counts: {},
    links: {},
    children: {},
    original: {},
    active: {},
    seen: {},
    history: [],
    latest: None,
    candidate: None,
    frames: [],
    tail: 0,
    store: None,
    writing: false,
  })
}

///|
fn DeliveryRow::detached(self : DeliveryRow) -> DeliveryRow {
  {
    key: self.key.copy(),
    group: self.group.copy(),
    values: self.values.copy(),
  }
}

///|
/// Retrieve a copy of the current primary row, including unaccepted revisions.
pub fn DeliveryMonitor::row(
  self : DeliveryMonitor,
  key : Array[String],
) -> DeliveryRow? {
  self.rows.get(key).map(r => r.detached())
}

///|
pub fn DeliveryMonitor::target(
  self : DeliveryMonitor,
  child : Array[String],
) -> Array[String]? {
  self.links.get(child).map(k => k.copy())
}

///|
pub fn DeliveryMonitor::latest(self : DeliveryMonitor) -> DeliveryPoint? {
  self.latest
}

///|
fn delivery_width_ok(parts : Array[String], width : Int32) -> Bool {
  !parts.is_empty() &&
  !parts.contains("") &&
  (width == 0 || width == parts.length())
}

///|
/// Validate all operations against the unchanged state. Distinct namespaces
/// allow a primary key and a child key to have the same spelling.
fn DeliveryMonitor::validate_batch(
  self : DeliveryMonitor,
  batch : DeliveryBatch,
  stored_rows~ : Int32 = 0,
) -> Result[DeliveryWidths, String] {
  if batch.period < 0 ||
    batch.revision < 0 ||
    self.frames.length() == 2147483647 {
    return Err("Invalid delivery number")
  }
  match self.latest {
    Some(p) if p.period == batch.period =>
      if p.revision == 2147483647 || p.revision + 1 != batch.revision {
        return Err("Expected consecutive revision")
      }
    Some(p) if p.period > batch.period => return Err("Period out of order")
    _ => if batch.revision != 0 { return Err("Expected revision zero") }
  }
  let w : DeliveryWidths = { ..self.widths, }
  let touched : Map[Array[String], Bool] = Map([])
  let children : Map[Array[String], Bool] = Map([])
  let mut total = self.rows.length() + stored_rows
  for op in batch.changes {
    let (key, child) = match op {
      Put(row) => {
        if !delivery_width_ok(row.group, w.group) ||
          (w.values >= 0 && row.values.length() != w.values) {
          return Err("Invalid group or value width")
        }
        if !self.rows.contains(row.key) {
          if total == 2147483647 {
            return Err("Too many primary rows")
          }
          total += 1
        }
        w.group = row.group.length()
        w.values = row.values.length()
        (Some(row.key), None)
      }
      Delete(key) => {
        if !self.rows.contains(key) {
          return Err("Unknown primary row")
        }
        total -= 1
        (Some(key), None)
      }
      Link(child, key) => (Some(key), Some(child))
      Unlink(child) => {
        if !self.links.contains(child) {
          return Err("Unknown child row")
        }
        (None, Some(child))
      }
    }
    if key is Some(k) {
      if !delivery_width_ok(k, w.key) {
        return Err("Invalid primary key")
      }
      w.key = k.length()
      if child is None {
        if touched.contains(k) {
          return Err("Repeated primary key in delta")
        }
        touched[k] = true
      }
    }
    if child is Some(c) {
      if !delivery_width_ok(c, w.child) || children.contains(c) {
        return Err("Invalid or repeated child key in delta")
      }
      w.child = c.length()
      children[c] = true
    }
  }
  Ok(w)
}

///|
fn DeliveryMonitor::adjust_group(
  self : DeliveryMonitor,
  group : Array[String],
  delta : Int32,
) -> Unit {
  let n = self.counts.get(group).unwrap_or(0) + delta
  if n == 0 {
    self.counts.remove(group)
  } else {
    self.counts[group] = n
  }
}

///|
fn DeliveryMonitor::replace_link(
  self : DeliveryMonitor,
  child : Array[String],
  target : Array[String]?,
) -> Unit {
  if self.links.get(child) is Some(old) {
    let members = self.children[old]
    members.remove(child)
    if members.is_empty() {
      self.children.remove(old)
    }
    self.links.remove(child)
  }
  if target is Some(k) {
    if !self.children.contains(k) {
      self.children[k] = {}
    }
    self.children[k][child] = true
    self.links[child] = k
  }
}

///|
fn DeliveryMonitor::advance(self : DeliveryMonitor, period : Int32) -> Unit {
  if self.latest is Some(last) &&
    last.period < period &&
    self.candidate is Some(sample) {
    if self.history.length() == self.policy.window {
      self.history.remove(0) |> ignore
    }
    self.history.push((last, sample))
    self.original = Map([])
  }
}

///|
fn delivery_sample_copy(sample : VolumeSample) -> VolumeSample {
  {
    total: sample.total,
    partitions: sample.partitions.map(p => {
      group: p.group.copy(),
      count: p.count,
    }),
  }
}

///|
fn DeliveryMonitor::commit_batch(
  self : DeliveryMonitor,
  batch : DeliveryBatch,
  stored_rows~ : Int32 = 0,
) -> DeliveryReport {
  self.advance(batch.period)
  let point : DeliveryPoint = {
    period: batch.period,
    revision: batch.revision,
  }
  let touched : Map[Array[String], Bool] = Map([])
  let check_links : Map[Array[String], Bool] = Map([])
  let mut added = 0
  let mut removed = 0
  let mut updated = 0
  let mut moved = 0
  for op in batch.changes {
    let (key, next) = match op {
      Put(row) => (row.key, Some(row))
      Delete(key) => (key, None)
      Link(child, key) => {
        check_links[child] = true
        self.replace_link(child, Some(key))
        continue
      }
      Unlink(child) => {
        check_links[child] = true
        self.replace_link(child, None)
        continue
      }
    }
    touched[key] = true
    let old = self.rows.get(key)
    if old == next {
      continue
    }
    if self.policy.stable_keys &&
      !self.history.is_empty() &&
      !self.original.contains(key) {
      self.original[key] = old.map(row => row.group)
    }
    if old is Some(row) {
      self.adjust_group(row.group, -1)
    }
    if next is Some(row) {
      self.adjust_group(row.group, 1)
      self.rows[key] = row
      if old is Some(prior) {
        updated += 1
        if prior.group != row.group {
          moved += 1
        }
      } else {
        added += 1
      }
    } else {
      self.rows.remove(key)
      removed += 1
    }
    // Only existence changes can invalidate an unchanged child's link.
    if (old is None || next is None) && self.children.get(key) is Some(children) {
      for child, _ in children {
        check_links[child] = true
      }
    }
  }
  let partitions : Array[ManifestPartition] = self.counts
    .iter()
    .map(pair => { group: pair.0.copy(), count: pair.1, })
    .collect()
  partitions.sort_by((a, b) => compare_csv_key(a.group, b.group))
  let sample : VolumeSample = {
    total: self.rows.length() + stored_rows,
    partitions,
  }
  let p = self.policy
  // Validation enforces complete, disjoint nonempty groups and bounded policy.
  let scores = review_volumes(
    self.history.map(h => h.1),
    sample,
    min_history=p.min_history,
    min_drop=p.min_drop,
    mad_multiplier=p.mad_multiplier,
  ).unwrap()
  // review_volumes may borrow group keys from earlier samples. Detach only
  // the returned findings, not every group in every prior period.
  let volume = {
    ..scores,
    drops: scores.drops.map(v => { ..v, group: v.group.copy(), }),
  }
  let (status, evidence) = self.update_evidence(
    touched, check_links, volume, point,
  )
  self.latest = Some(point)
  self.candidate = if self.active.is_empty() {
    Some(delivery_sample_copy(sample))
  } else {
    None
  }
  {
    period: batch.period,
    revision: batch.revision,
    status,
    baseline: self.history.map(h => h.0),
    sample,
    volume,
    added,
    removed,
    updated,
    moved,
    checked_rows: touched.length(),
    checked_links: check_links.length(),
    open_count: self.active.length(),
    evidence,
  }
}
