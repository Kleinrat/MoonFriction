///|
/// Consume two externally sorted projections. The key and group are opaque,
/// injective tokens supplied by the host, never delimiter-joined field values.
/// Keep at most one candidate per side, even for a million identical keys.
pub struct CsvMergeCursor {
  priv mut current : String?
  priv mut empty : Bool
  priv mut prior : (String, String)?
  priv mut now : (String, String)?
  priv mut n0 : Int32
  priv mut n1 : Int32
  priv count : (String, String) -> Unit
  priv event : (String, String, String, String, String, String) -> Unit
}

///|
/// count(group, category) records contributions to the group ledger.
/// event(kind, key, old group, old location, new group, new location) carries
/// unambiguous changes. For conflicts the location slots contain row counts.
pub fn CsvMergeCursor::new(
  count : (String, String) -> Unit,
  event : (String, String, String, String, String, String) -> Unit,
) -> CsvMergeCursor {
  {
    current: None,
    empty: false,
    prior: None,
    now: None,
    n0: 0,
    n1: 0,
    count,
    event,
  }
}

///|
pub fn CsvMergeCursor::finish(self : CsvMergeCursor) -> Unit {
  guard self.current is Some(key) else { return }
  if self.empty || self.n0 > 1 || self.n1 > 1 {
    if self.prior is Some((group, _)) {
      (self.count)(group, "conflict_old")
    }
    if self.now is Some((group, _)) {
      (self.count)(group, "conflict_new")
    }
    (self.event)(
      if self.empty {
        "empty_key"
      } else {
        "duplicate_key"
      },
      key,
      "",
      self.n0.to_string(),
      "",
      self.n1.to_string(),
    )
  } else {
    match (self.prior, self.now) {
      (Some((a, span)), None) => {
        (self.count)(a, "missing")
        (self.event)("missing", key, a, span, "", "")
      }
      (None, Some((b, span))) => {
        (self.count)(b, "added")
        (self.event)("added", key, "", "", b, span)
      }
      (Some((a, left)), Some((b, right))) if a != b => {
        (self.count)(a, "moved_out")
        (self.count)(b, "moved_in")
        (self.event)("moved", key, a, left, b, right)
      }
      (Some((a, _)), Some(_)) => (self.count)(a, "unchanged")
      (None, None) => ()
    }
  }
  self.current = None
  self.prior = None
  self.now = None
  self.n0 = 0
  self.n1 = 0
}

///|
/// Feed adjacent runs of equal keys, then call finish once after the final row.
pub fn CsvMergeCursor::feed(
  self : CsvMergeCursor,
  key : String,
  blank : Bool,
  after : Bool,
  group : String,
  location : String,
) -> Unit {
  if self.current != Some(key) {
    self.finish()
    self.current = Some(key)
    self.empty = blank
  }
  if after {
    self.n1 += 1
    if self.n1 == 1 {
      self.now = Some((group, location))
    } else {
      (self.count)(group, "conflict_new")
    }
  } else {
    self.n0 += 1
    if self.n0 == 1 {
      self.prior = Some((group, location))
    } else {
      (self.count)(group, "conflict_old")
    }
  }
}

///|
pub fn CsvGroupBalance::alert(
  self : CsvGroupBalance,
  min_loss : Int32,
  min_percent : Int32,
) -> Bool {
  let loss = self.old_count - self.new_count
  loss >= min_loss &&
  loss.to_int64() * 100L >= self.old_count.to_int64() * min_percent.to_int64()
}

///|
pub fn CsvGroupBalance::loss_reason(self : CsvGroupBalance) -> String {
  if self.new_count == 0 {
    "group_disappeared"
  } else if self.new_count < self.old_count {
    "group_decreased"
  } else {
    "count_offset"
  }
}
