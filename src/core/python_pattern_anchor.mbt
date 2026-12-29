///|
// MoonBit's $ asserts strict EOF. Python also permits the position
// BEFORE a final LF, which a later atom can still consume (e.g. a$\n).
// Keep the ordinary route and the two possible routes after the first
// such assertion. Both special routes store the prefix *before* the LF;
// append the real LF and EOF once, when finishing the whole expression.
priv struct PythonPattern {
  raw : PythonPart
  pending : PythonPart?
  consumed : PythonPart?
  // Reachability of a suffix on the last LF. The values are ordered
  // Never < AtStart < Always, so intersection=min and union=max.
  stay : Int32
  take : Int32
  eof : Bool
}

///|
priv struct PythonPart {
  regex : @string.Regex
  cost : Int32
}

///|
const PyNever = 0

///|
const PyAtStart = 1

///|
const PyAlways = 2

///|
fn PythonPattern::character(regex : @string.Regex, lf : Bool) -> PythonPattern {
  {
    raw: { regex, cost: 1, },
    pending: None,
    consumed: None,
    stay: PyNever,
    take: if lf {
      PyAlways
    } else {
      PyNever
    },
    eof: false,
  }
}

///|
fn PythonPattern::assertion(c : Char) -> PythonPattern {
  let start = c == '^' || c == 'A'
  let dollar = c == '$'
  {
    raw: { regex: if start { re"^" } else { re"$" }, cost: 1, },
    pending: if dollar {
      Some({ regex: re"", cost: 0, })
    } else {
      None
    },
    consumed: None,
    stay: if start {
      PyAtStart
    } else if dollar {
      PyAlways
    } else {
      PyNever
    },
    take: PyNever,
    eof: !start,
  }
}

///|
fn PythonPattern::finish(self : PythonPattern) -> @string.Regex {
  let mut out = self.raw.regex
  for route in [self.pending, self.consumed] {
    if route is Some(part) {
      out = out | (part.regex + re"\n$")
    }
  }
  out
}

///|
fn PythonPart::join(
  self : PythonPart,
  other : PythonPart,
  alternate~ : Bool = false,
) -> PythonPart raise XmlPatternError {
  let cost = self.cost + other.cost + (if alternate { 1 } else { 0 })
  if cost > XmlMaxPieces {
    raise InvalidXmlPattern("Pattern exceeds the expansion budget")
  }
  let regex = if alternate {
    self.regex | other.regex
  } else {
    self.regex + other.regex
  }
  { regex, cost, }
}

///|
fn python_or(
  a : PythonPart?,
  b : PythonPart?,
) -> PythonPart? raise XmlPatternError {
  match (a, b) {
    (None, _) => b
    (_, None) => a
    (Some(x), Some(y)) => Some(x.join(y, alternate=true))
  }
}

///|
fn python_guard(
  route : PythonPart?,
  condition : Int32,
) -> PythonPart? raise XmlPatternError {
  match (route, condition) {
    (Some(x), PyAtStart) => Some(x.join({ regex: re"^", cost: 1, }))
    (_, PyNever) => None
    _ => route
  }
}

///|
fn PythonPart::prefix(
  self : PythonPart,
  route : PythonPart?,
) -> PythonPart? raise XmlPatternError {
  guard route is Some(suffix) else { return None }
  Some(self.join(suffix))
}

///|
fn PythonPattern::join(
  self : PythonPattern,
  b : PythonPattern,
  alternate~ : Bool,
) -> PythonPattern raise XmlPatternError {
  let raw = self.raw.join(b.raw, alternate~)
  if alternate {
    return {
      raw,
      pending: python_or(self.pending, b.pending),
      consumed: python_or(self.consumed, b.consumed),
      stay: self.stay.max(b.stay),
      take: self.take.max(b.take),
      eof: self.eof || b.eof,
    }
  }
  // In a sequence the first pre-LF assertion is either in b, or already
  // seen. In the latter case b can stay put, consume LF, or run at EOF.
  {
    raw,
    pending: python_or(
      self.raw.prefix(b.pending),
      python_guard(self.pending, b.stay),
    ),
    consumed: python_or(
      self.raw.prefix(b.consumed),
      python_or(
        python_guard(self.pending, b.take),
        if b.eof {
          self.consumed
        } else {
          None
        },
      ),
    ),
    stay: self.stay.min(b.stay),
    take: self.stay.min(b.take).max(if b.eof { self.take } else { PyNever }),
    eof: self.eof && b.eof,
  }
}

///|
// Balanced trees avoid a deep alternation chain and quadratic flattening
// by the regex sequence constructor.
fn python_fold(
  parts : Array[PythonPattern],
  alternate~ : Bool,
) -> PythonPattern raise XmlPatternError {
  fn combine(lo : Int32, hi : Int32) -> PythonPattern raise XmlPatternError {
    if hi - lo == 1 {
      return parts[lo]
    }
    let mid = lo + (hi - lo) / 2
    combine(lo, mid).join(combine(mid, hi), alternate~)
  }
  if parts.is_empty() {
    return {
      raw: { regex: re"", cost: 1, },
      pending: None,
      consumed: None,
      stay: PyAlways,
      take: PyNever,
      eof: true,
    }
  }
  combine(0, parts.length())
}

///|
fn PythonPart::repeat(
  self : PythonPart,
  lower : Int32,
  upper : Int32?,
) -> PythonPart raise XmlPatternError {
  let copies = upper.unwrap_or(lower + 1).max(1)
  if copies > XmlMaxPieces / self.cost.max(1) {
    raise InvalidXmlPattern("Pattern exceeds the expansion budget")
  }
  let cost = copies * self.cost
  if upper is Some(0) {
    return { regex: re"", cost, }
  }
  if lower <= 256 && upper.unwrap_or(0) <= 256 {
    return { regex: self.regex.repeat(min=lower, max?=upper), cost, }
  }
  let mut regex = re""
  let mut required = lower
  while required > 0 {
    let n = required.min(256)
    regex = regex + self.regex.repeat(min=n, max=n)
    required -= n
  }
  if upper is Some(limit) {
    let mut optional = limit - lower
    while optional > 0 {
      let n = optional.min(256)
      regex = regex + self.regex.repeat(max=n)
      optional -= n
    }
  } else {
    regex = regex + self.regex.repeat()
  }
  { regex, cost, }
}

///|
fn PythonPattern::quantified(
  self : PythonPattern,
  lower : Int32,
  upper : Int32?,
) -> PythonPattern raise XmlPatternError {
  if lower == 1 && upper == Some(1) {
    return self
  }
  let raw = self.raw.repeat(lower, upper)
  let stay = if lower == 0 { PyAlways } else { self.stay }
  let take = if upper == Some(0) {
    PyNever
  } else if lower > 1 && !self.eof {
    self.stay.min(self.take)
  } else {
    self.take
  }
  let eof = lower == 0 || self.eof
  if upper == Some(0) || (self.pending is None && self.consumed is None) {
    return { raw, pending: None, consumed: None, stay, take, eof, }
  }
  if lower > 1 {
    let half = lower / 2
    let a = self.quantified(half, Some(half))
    let b = self.quantified(lower - half, upper.map(n => n - half))
    return a.join(b, alternate=false)
  }
  // With minimum 0 or 1, any number of ordinary copies can precede
  // the first special copy. At most one further copy needs to consume
  // the last LF; any later zero-width copies can be omitted.
  let prefix = self.raw.repeat(0, upper.map(n => n - 1))
  let pending = prefix.prefix(self.pending)
  let mut consumed = prefix.prefix(self.consumed)
  if upper != Some(1) && self.take != PyNever && self.pending is Some(_) {
    let shorter = self.raw.repeat(0, upper.map(n => n - 2))
    consumed = python_or(
      consumed,
      shorter.prefix(python_guard(self.pending, self.take)),
    )
  }
  { raw, pending, consumed, stay, take, eof, }
}
