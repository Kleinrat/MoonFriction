///|
// Python str group names use isidentifier(), not \w+. These small deltas
// are relative to the project's UCD 16 tables (third_party/unicode/LICENSE)
// after removing the existing Python 3.12 word delta. Reproduce by comparing
// chr(i).isidentifier() and ("_"+chr(i)).isidentifier() for all scalars.
// Build only when the parser encounters a non-ASCII group name.
fn python_identifier_ranges(start : Bool) -> Array[(Int32, Int32)] {
  let ranges = [(95, 95)]
  for kind in ["Lu", "Ll", "Lt", "Lm", "Lo", "Nl"] {
    decode_ranges(unicode_categories.get(kind).unwrap(), ranges)
  }
  let excluded = []
  decode_ranges(python_word_exclusions, excluded)
  if start {
    decode_ranges("1885-1886 2118 212E", ranges)
    decode_ranges("E33 EB3 FF9E-FF9F", excluded)
  } else {
    for kind in ["Mc", "Mn", "Nd", "Pc"] {
      decode_ranges(unicode_categories.get(kind).unwrap(), ranges)
    }
    decode_ranges("B7 387 1369-1371 19DA 2118 212E", ranges)
    decode_ranges(
      "897 10D69-10D6D 10EFC 113B8-113C0 113C2 113C5 113C7-113CA 113CC-113D0 113D2 113E1-113E2 11F5A 1611E-1612F 1E5EE-1E5EF",
      excluded,
    )
  }
  decode_ranges(
    "37A 2E2F FC5E-FC63 FDFA-FDFB FE70 FE72 FE74 FE76 FE78 FE7A FE7C FE7E", excluded,
  )
  subtract_ranges(normalize_ranges(ranges), normalize_ranges(excluded))
}

///|
fn PyParse::name(self : PyParse, end : Char) -> String raise XmlPatternError {
  let p = self.cursor
  let out = StringBuilder()
  let start = p.index
  while p.peek() is Some(c) && c != end {
    let first = start == p.index
    let valid = match c {
      'a'..<='z' | 'A'..<='Z' | '_' => true
      '0'..<='9' => !first
      _ if c.is_ascii() => false
      _ => {
        let ranges = self.identifiers.get_or_init(first, () => {
          python_identifier_ranges(first)
        })
        python_case_contains(ranges, c.to_int())
      }
    }
    if !valid {
      raise InvalidXmlPattern("Invalid Python group name")
    }
    out.write_char(c)
    p.index += 1
  }
  if p.index == start || p.peek() != Some(end) {
    raise InvalidXmlPattern("Empty or unclosed Python group name")
  }
  p.index += 1
  out.to_string()
}

///|
fn PyParse::named_group(self : PyParse) -> Int32 raise XmlPatternError {
  let name = self.name(')')
  guard self.names.get(name) is Some(id) else {
    raise InvalidXmlPattern("Unknown Python group name")
  }
  id
}

///|
fn PyParse::check_group(
  self : PyParse,
  id : Int32,
  condition~ : Bool = false,
) -> Unit raise XmlPatternError {
  // Only a numeric conditional may point forward. An enclosing group may
  // be tested, but a backreference always needs a closed capture.
  if (!condition || self.behind is Some(_)) &&
    !(self.widths.get(id - 1) is Some(Some(_))) {
    raise InvalidXmlPattern(
      "Invalid Python reference to an open or unknown group",
    )
  }
  if self.behind is Some(previous) && id > previous {
    raise InvalidXmlPattern(
      "Cannot refer to a group defined in the same Python lookbehind",
    )
  }
}

///|
fn PyParse::condition(self : PyParse) -> Int32 raise XmlPatternError {
  let p = self.cursor
  let id = if p.peek() is Some('0'..<='9') {
    let n = p.quantity()
    if n == 0 || p.peek() != Some(')') {
      raise InvalidXmlPattern("Invalid Python conditional group number")
    }
    p.index += 1
    self.max_condition = self.max_condition.max(n)
    n
  } else {
    self.named_group()
  }
  self.check_group(id, condition=true)
  id
}

///|
// -1 means variable width. A reference reuses the closed group's width,
// never its AST. Repeated references can grow exponentially, so saturate
// just beyond CPython's largest encodable lookbehind distance.
fn PyNode::fixed_width(self : PyNode, widths : Array[Int64?]) -> Int64 {
  let limit = 4_294_967_296L
  match self {
    Chars(_) => 1L
    Assert(_) | Look(_, _, _) => 0L
    Ref(id, _) => widths[id - 1].unwrap()
    Group(_, body) | Atomic(body) => body.fixed_width(widths)
    Seq(nodes) => {
      let mut sum = 0L
      for node in nodes {
        let width = node.fixed_width(widths)
        if width < 0L {
          return -1L
        }
        sum = (sum + width).min(limit)
      }
      sum
    }
    Alt(nodes) => {
      let first = nodes[0].fixed_width(widths)
      for i in 1..<nodes.length() {
        if nodes[i].fixed_width(widths) != first {
          return -1L
        }
      }
      first
    }
    Conditional(_, yes, no) => {
      let width = yes.fixed_width(widths)
      if no.fixed_width(widths) == width {
        width
      } else {
        -1L
      }
    }
    Repeat(body, lower, upper, _) => {
      let width = body.fixed_width(widths)
      if upper == Some(0) || width == 0L {
        0L
      } else if width < 0L || upper != Some(lower) {
        -1L
      } else {
        (width * lower.to_int64()).min(limit)
      }
    }
  }
}
