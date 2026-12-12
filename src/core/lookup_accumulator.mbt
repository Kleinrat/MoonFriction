///|
/// Incremental reconciliation of projected key tuples. Supply all master keys
/// before the first detail. Each call borrows its input only until it returns.
/// The index keeps the first occurrence of each distinct complete master key,
/// the location of its second occurrence, and a bounded sample per issue group.
pub struct LookupAccumulator {
  priv width : Int32
  priv limit : Int32
  priv trim : Bool
  priv mut index : LookupIndex
  priv normalized : Array[String]
  priv mut masters : Int32
  priv mut details : Int32
  priv mut matched : Int32
  priv missing : LookupGroup
  priv ambiguous : LookupGroup
  priv empty : LookupGroup
  priv duplicate : LookupGroup
  priv blank : LookupGroup
  priv unused : LookupGroup
  priv mut visit : ((LookupFinding, LookupExample) -> Unit)?
  priv mut close_output : (() -> Unit)?
  priv mut failure : String?
  priv mut finished : Bool
}

///|
pub fn LookupAccumulator::new(
  key_width : Int32,
  max_examples~ : Int32 = 5,
  trim_keys~ : Bool = false,
) -> Result[LookupAccumulator, String] {
  if key_width <= 0 || max_examples < 0 {
    return Err("Expected a positive key width and a nonnegative sample limit")
  }
  Ok({
    width: key_width,
    limit: max_examples,
    trim: trim_keys,
    index: LookupIndex::new(),
    normalized: [],
    masters: 0,
    details: 0,
    matched: 0,
    missing: LookupGroup::new(),
    ambiguous: LookupGroup::new(),
    empty: LookupGroup::new(),
    duplicate: LookupGroup::new(),
    blank: LookupGroup::new(),
    unused: LookupGroup::new(),
    visit: None,
    close_output: None,
    failure: None,
    finished: false,
  })
}

///|
fn LookupAccumulator::record(
  self : LookupAccumulator,
  group : LookupGroup,
  kind : LookupFinding,
  raw : Array[String],
  start : Int32,
  end : Int32,
  master_lines : Array[(Int32, Int32)],
) -> Unit {
  group.count += 1
  if group.count <= self.limit || self.visit is Some(_) {
    // A detail probe can borrow substrings of the input chunk. Detach
    // only retained examples, leaving clean rows free of character copies.
    let saved = if kind.is_master() || self.visit is Some(_) {
      raw.copy()
    } else {
      raw.map(v => String::from_iter(v.iter()))
    }
    let item = { key: saved, lines: (start, end), master_lines, }
    if group.count <= self.limit {
      group.examples.push(item)
    }
    if self.visit is Some(emit) {
      emit(kind, item)
    }
  }
}

///|
fn LookupAccumulator::observe(
  self : LookupAccumulator,
  master : Bool,
  raw : Array[String],
  start : Int32,
  end : Int32,
) -> Unit {
  let key = if self.trim {
    self.normalized.clear()
    for part in raw {
      self.normalized.push(trim_identifier(part).to_owned())
    }
    self.normalized
  } else {
    raw
  }
  let index = self.index
  if master {
    self.masters += 1
  } else {
    self.details += 1
  }
  if key.contains("") {
    if master {
      self.record(self.blank, EmptyMaster, raw, start, end, [])
    } else {
      self.record(self.empty, EmptyReference, raw, start, end, [])
    }
    return
  }
  let hash = key.hash()
  let slot = index.find(key, hash)
  if master {
    if slot < 0 {
      if self.trim && raw != key {
        index.originals[index.size] = raw.copy()
      }
      index.insert(key, hash, start, end)
    } else {
      let page = index.pages[slot / index.capacity]
      let row = slot % index.capacity
      let seconds = match page.second {
        Some(array) => array
        None => {
          let array = FixedArray::make(index.capacity, None)
          page.second = Some(array)
          array
        }
      }
      if seconds[row] is None {
        seconds[row] = Some((start, end))
      }
      self.record(self.duplicate, DuplicateMaster, raw, start, end, [
        (page.starts[row], page.end_line(row)),
      ])
    }
  } else if slot < 0 {
    self.record(self.missing, MissingReference, raw, start, end, [])
  } else {
    let page = index.pages[slot / index.capacity]
    let row = slot % index.capacity
    let first = page.starts[row].abs()
    page.starts[row] = -first
    if page.second is Some(seconds) && seconds[row] is Some(other) {
      self.record(self.ambiguous, AmbiguousReference, raw, start, end, [
        (first, page.end_line(row)),
        other,
      ])
    } else {
      self.matched += 1
    }
  }
}

///|
/// Supply one projected key with its one-based inclusive physical line span.
/// Invalid input invalidates the report, even if a caller ignores the error.
pub fn LookupAccumulator::feed(
  self : LookupAccumulator,
  key : Array[String],
  master~ : Bool,
  start_line~ : Int32,
  end_line~ : Int32,
) -> Result[Unit, String] {
  if self.finished {
    return Err("Reconciliation already finished")
  }
  if self.failure is Some(e) {
    return Err(e)
  }
  let error = if key.length() != self.width {
    "Unexpected key width"
  } else if start_line <= 0 || end_line < start_line {
    "Invalid physical line span"
  } else if master && self.details > 0 {
    "Master rows cannot follow detail rows"
  } else if (if master { self.masters } else { self.details }) == 2147483647 {
    "Too many rows for reconciliation"
  } else {
    self.observe(master, key, start_line, end_line)
    return Ok(())
  }
  self.failure = Some(error)
  Err(error)
}

///|
/// Finalize unused keys in insertion order. Repeated calls do not double-count.
pub fn LookupAccumulator::finish(
  self : LookupAccumulator,
) -> Result[LookupReport, String] {
  if self.failure is Some(e) {
    return Err(e)
  }
  if !self.finished {
    self.finished = true
    let index = self.index
    for i in 0..<index.size {
      let page = index.pages[i / index.capacity]
      let row = i % index.capacity
      if page.starts[row] > 0 {
        if self.unused.count >= self.limit && self.visit is None {
          self.unused.count += 1
        } else {
          self.record(
            self.unused,
            UnusedMaster,
            index.raw(i, self.width),
            page.starts[row],
            page.end_line(row),
            [],
          )
        }
      }
    }
    self.index = LookupIndex::new()
    self.visit = None
    if self.close_output is Some(close) {
      self.close_output = None
      close()
    }
  }
  Ok({
    master_rows: self.masters,
    detail_rows: self.details,
    matched: self.matched,
    missing_reference: self.missing,
    ambiguous_reference: self.ambiguous,
    empty_reference: self.empty,
    duplicate_master: self.duplicate,
    empty_master: self.blank,
    unused_master_keys: self.unused,
  })
}
