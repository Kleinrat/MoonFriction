///|
// A separate ordered program is needed only if regular-language matching
// loses information (captures, assertions, atomic choices or scoped flags).
priv struct PyParse {
  cursor : XmlPatternParser
  closed : Array[Bool]
  mut intervals : Int32
}

///|
fn PyParse::chars(
  self : PyParse,
  ranges : Array[(Int32, Int32)],
  insensitive : Bool,
) -> PyNode raise XmlPatternError {
  let values = if insensitive { python_case_ranges(ranges) } else { ranges }
  self.intervals += values.length()
  if self.intervals > XmlMaxPieces {
    raise InvalidXmlPattern("Pattern exceeds the expansion budget")
  }
  Chars(values)
}

///|
fn PyParse::slash(
  self : PyParse,
  insensitive : Bool,
) -> PyNode raise XmlPatternError {
  let p = self.cursor
  // Exactly three octal digits take precedence over a group reference.
  if p.peek() is Some('1'..<='9') {
    let octal = p.peek() is Some('0'..<='7') &&
      p.peek(offset=1) is Some('0'..<='7') &&
      p.peek(offset=2) is Some('0'..<='7')
    if !octal {
      let mut id = p.peek().unwrap().to_int() - 48
      p.index += 1
      if p.peek() is Some('0'..<='9' as digit) {
        id = id * 10 + digit.to_int() - 48
        p.index += 1
      }
      if self.closed.get(id - 1) != Some(true) {
        raise InvalidXmlPattern(
          "Invalid Python reference to an open or unknown group",
        )
      }
      return Ref(id, insensitive)
    }
  }
  match p.escape() {
    Ok(set) => self.chars(set.ranges, insensitive)
    Err(message) => raise InvalidXmlPattern(message)
  }
}

///|
fn PyParse::group(
  self : PyParse,
  depth : Int32,
  insensitive : Bool,
) -> (PyNode, Int32) raise XmlPatternError {
  let p = self.cursor
  let mut flag = insensitive
  let mut ahead = None
  let mut id = 0
  if p.peek() == Some('?') {
    p.index += 1
    match p.peek() {
      Some(':') => p.index += 1
      Some('=' | '!' as direction) => {
        p.index += 1
        ahead = Some(direction == '=')
      }
      Some('i') if p.peek(offset=1) == Some(':') => {
        p.index += 2
        flag = true
      }
      Some('-') if p.peek(offset=1) == Some('i') &&
        p.peek(offset=2) == Some(':') => {
        p.index += 3
        flag = false
      }
      _ =>
        raise InvalidXmlPattern(
          "Unsupported Python group or flag. Use numbered groups, (?:...), (?=...), (?!...), (?i:...) or (?-i:...).",
        )
    }
  } else {
    self.closed.push(false)
    id = self.closed.length()
  }
  let (node, cost) = self.expression(depth + 1, flag)
  if p.peek() != Some(')') {
    raise InvalidXmlPattern("Unclosed Python group")
  }
  p.index += 1
  if id != 0 {
    self.closed[id - 1] = true
    (Group(id, node), cost)
  } else if ahead is Some(positive) {
    (Ahead(positive, node), cost)
  } else {
    (node, cost)
  }
}

///|
fn PyParse::expression(
  self : PyParse,
  depth : Int32,
  insensitive : Bool,
) -> (PyNode, Int32) raise XmlPatternError {
  if depth > 64 {
    raise InvalidXmlPattern("Pattern group nesting exceeds 64")
  }
  let p = self.cursor
  let alternatives = []
  let mut branch : Array[PyNode] = []
  let mut cost = 0
  while p.peek() is Some(c) && c != ')' {
    if cost >= XmlMaxPieces {
      raise InvalidXmlPattern("Pattern exceeds the expansion budget")
    }
    if c == '?' || c == '+' || c == '*' || p.python_count() {
      raise InvalidXmlPattern("Unexpected Python repetition operator")
    }
    p.index += 1
    if c == '|' {
      alternatives.push(PyNode::Seq(branch))
      branch = []
      cost += 1
      continue
    }
    let assertion = match c {
      '^' | '$' => Some(c)
      '\\' if p.peek() is Some('A' | 'Z' | 'b' | 'B' as mark) => {
        p.index += 1
        Some(mark)
      }
      _ => None
    }
    if assertion is Some(a) {
      branch.push(Assert(a))
      cost += 1
      continue
    }
    let (node, units) = match c {
      '(' => self.group(depth, insensitive)
      '[' => (self.chars(p.python_class(insensitive~), false), 1)
      '.' => (self.chars([(0, 9), (11, 0x10FFFF)], false), 1)
      '\\' => (self.slash(insensitive), 1)
      _ => (self.chars([(c.to_int(), c.to_int())], insensitive), 1)
    }
    let (minimum, maximum, mode) = p.python_repeat()
    let copies = maximum.unwrap_or(minimum + 1).max(1)
    if copies > (XmlMaxPieces - cost) / units {
      raise InvalidXmlPattern("Pattern exceeds the expansion budget")
    }
    cost += copies * units
    if minimum == 1 && maximum == Some(1) && mode != 'p' {
      branch.push(node)
    } else {
      branch.push(Repeat(node, minimum, maximum, mode))
    }
  }
  // Frictionless prepends ^ and appends $ without grouping the branches.
  if depth == 0 {
    branch.push(Assert('$'))
  }
  if alternatives.is_empty() {
    return (Seq(branch), cost.max(1))
  }
  alternatives.push(Seq(branch))
  (Alt(alternatives), cost.max(1))
}

///|
fn python_program(source : String) -> Result[(PyNode, Int32), String] {
  if source.length() > XmlMaxPieces {
    return Err("Pattern exceeds the expansion budget")
  }
  let state : PyParse = {
    cursor: {
      chars: source.to_array(),
      index: 0,
      legacy_anchors: true,
      rewrite: None,
    },
    closed: [],
    intervals: 0,
  }
  let (program, _) = state.expression(0, false) catch {
    InvalidXmlPattern(message) => return Err(message)
  }
  if state.cursor.peek() != None {
    return Err("Unmatched closing parenthesis")
  }
  Ok((program, state.closed.length()))
}
