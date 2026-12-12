///|
#derive(ToJson, Eq, Debug)
pub(all) struct CodeWitness {
  lines : (Int32, Int32)
  expected : String
  kind : String
}

///|
#derive(ToJson, Eq, Debug)
pub(all) struct CodeReassignment {
  code : String
  before : String
  after : String
  before_lines : (Int32, Int32)
  after_lines : (Int32, Int32)
  mut references : Int32
  mut previous : Int32
  mut current : Int32
  mut other : Int32
  mut unknown : Int32
  examples : Array[CodeWitness]
}

///|
#derive(ToJson, Eq, Debug)
pub(all) struct CodeDriftReport {
  before_rows : Int32
  after_rows : Int32
  reference_rows : Int32
  stable : Int32
  unresolved : Int32
  changed_references : Int32
  changes : Array[CodeReassignment]
}

///|
/// Checks whether any reference could resolve to a different owner. Use
/// reconciliation separately for codes missing from either dictionary.
pub fn CodeDriftReport::is_clean(self : CodeDriftReport) -> Bool {
  self.changed_references == 0
}

///|
/// Supply unique code-to-owner assignments in two batches, then references.
/// Only the old dictionary is indexed in full. During the second batch the
/// sign of the first line marks shared codes. Keep details only for changes.
pub struct CodeAudit {
  priv mut codes : LookupIndex
  priv owners : Array[String]
  priv new_only : Map[String, Int32]
  priv changed : Map[Int32, CodeReassignment]
  priv probe : Array[String]
  priv limit : Int32
  priv mut after_rows : Int32
  priv mut references : Int32
  priv mut unresolved : Int32
  priv mut affected : Int32
  priv mut error : String?
  priv mut result : CodeDriftReport?
}

///|
pub fn CodeAudit::new(max_examples~ : Int32 = 5) -> Result[CodeAudit, String] {
  if max_examples < 0 {
    return Err("Expected a nonnegative sample limit")
  }
  Ok({
    codes: LookupIndex::new(),
    owners: [],
    new_only: {},
    changed: {},
    probe: [""],
    limit: max_examples,
    after_rows: 0,
    references: 0,
    unresolved: 0,
    affected: 0,
    error: None,
    result: None,
  })
}

///|
fn CodeAudit::fail(self : CodeAudit, message : String) -> Result[Unit, String] {
  self.error = Some(message)
  Err(message)
}

///|
/// Both dictionary columns must be nonempty. Multiple codes can share an owner.
/// An invalid or repeated assignment prevents a later partial report.
pub fn CodeAudit::assign(
  self : CodeAudit,
  code : String,
  owner : String,
  after~ : Bool,
  start_line~ : Int32,
  end_line~ : Int32,
) -> Result[Unit, String] {
  if self.result is Some(_) {
    return Err("Code audit already finished")
  }
  if self.error is Some(e) {
    return Err(e)
  }
  if self.references > 0 || (!after && self.after_rows > 0) {
    return self.fail("Expected old dictionary, new dictionary, then references")
  }
  if start_line < 1 || end_line < start_line {
    return self.fail("Invalid physical line span")
  }
  if code.is_empty() || owner.is_empty() {
    return self.fail("Empty code or owner at line " + start_line.to_string())
  }
  let index = self.codes
  if (if after { self.after_rows } else { index.size }) == 2147483647 {
    return self.fail("Too many dictionary rows")
  }
  self.probe[0] = code
  let hash = self.probe.hash()
  let i = index.find(self.probe, hash)
  if after {
    self.after_rows += 1
  }
  if i < 0 {
    if after {
      if self.new_only.contains(code) {
        return self.fail("Duplicate code at line " + start_line.to_string())
      }
      self.new_only[code] = start_line
    } else {
      index.insert(self.probe, hash, start_line, end_line)
      self.owners.push(owner)
    }
    return Ok(())
  }
  let page = index.pages[i / index.capacity]
  let row = i % index.capacity
  let first = page.starts[row]
  if !after || first < 0 {
    return self.fail("Duplicate code at line " + start_line.to_string())
  }
  page.starts[row] = -first
  let before = self.owners[i]
  if before != owner {
    self.changed[i] = {
      code,
      before,
      after: owner,
      before_lines: (first, page.end_line(row)),
      after_lines: (start_line, end_line),
      references: 0,
      previous: 0,
      current: 0,
      other: 0,
      unknown: 0,
      examples: [],
    }
  }
  Ok(())
}

///|
/// Classify one fact against both dictionaries. Empty expected owners are
/// explicitly unverified. Only a bounded prefix of each changed code is saved.
pub fn CodeAudit::reference(
  self : CodeAudit,
  code : String,
  expected : String,
  start_line~ : Int32,
  end_line~ : Int32,
) -> Result[Unit, String] {
  if self.result is Some(_) {
    return Err("Code audit already finished")
  }
  if self.error is Some(e) {
    return Err(e)
  }
  if start_line < 1 || end_line < start_line {
    return self.fail("Invalid physical line span")
  }
  if self.references == 2147483647 {
    return self.fail("Too many reference rows")
  }
  if self.references == 0 {
    self.new_only.clear()
    self.owners.clear()
  }
  self.references += 1
  self.probe[0] = code
  let index = self.codes
  let i = index.find(self.probe, self.probe.hash())
  if i < 0 || index.pages[i / index.capacity].starts[i % index.capacity] > 0 {
    self.unresolved += 1
  } else if self.changed.get(i) is Some(change) {
    self.affected += 1
    change.references += 1
    let kind = if expected.is_empty() {
      change.unknown += 1
      "unknown"
    } else if expected == change.before {
      change.previous += 1
      "previous"
    } else if expected == change.after {
      change.current += 1
      "current"
    } else {
      change.other += 1
      "other"
    }
    if change.examples.length() < self.limit {
      change.examples.push({ lines: (start_line, end_line), expected, kind, })
    }
  }
  Ok(())
}

///|
pub fn CodeAudit::finish(self : CodeAudit) -> Result[CodeDriftReport, String] {
  if self.error is Some(e) {
    return Err(e)
  }
  if self.result is Some(report) {
    return Ok(report)
  }
  let changes = []
  for i in 0..<self.codes.size {
    if self.changed.get(i) is Some(change) {
      changes.push(change)
    }
  }
  let report = {
    before_rows: self.codes.size,
    after_rows: self.after_rows,
    reference_rows: self.references,
    stable: self.references - self.unresolved - self.affected,
    unresolved: self.unresolved,
    changed_references: self.affected,
    changes,
  }
  self.codes = LookupIndex::new()
  self.new_only.clear()
  self.owners.clear()
  self.changed.clear()
  self.probe[0] = ""
  self.result = Some(report)
  Ok(report)
}
