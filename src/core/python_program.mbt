///|
// A separate ordered program is needed only if regular-language matching
// loses information (captures, assertions, atomic choices or scoped flags).
priv struct PyParse {
  cursor : XmlPatternParser
  widths : Array[Int64?] // None while the capture is open
  names : Map[String, Int32]
  identifiers : Map[Bool, Array[(Int32, Int32)]]
  mut max_condition : Int32
  mut behind : Int32? // number of groups preceding the outermost lookbehind
  mut intervals : Int32
}

///|
priv enum PyGroup {
  Capture(Int32)
  Plain
  Look(Bool, Bool)
  ByCapture(Int32)
  Atomic
}

///|
fn PyParse::chars(
  self : PyParse,
  ranges : Array[(Int32, Int32)],
  flags : PyFlags,
) -> PyNode raise XmlPatternError {
  let values = if flags.insensitive {
    python_case_ranges(ranges, ascii=flags.ascii)
  } else {
    ranges
  }
  self.intervals += values.length()
  if self.intervals > XmlMaxPieces {
    raise InvalidXmlPattern("Pattern exceeds the expansion budget")
  }
  Chars(values)
}

///|
fn PyParse::reference(
  self : PyParse,
  id : Int32,
  flags : PyFlags,
) -> PyNode raise XmlPatternError {
  self.check_group(id)
  let mode : PyCase = if !flags.insensitive {
    Exact
  } else if flags.ascii {
    Ascii
  } else {
    Unicode
  }
  Ref(id, mode)
}

///|
fn PyParse::slash(
  self : PyParse,
  flags : PyFlags,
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
      return self.reference(id, flags)
    }
  }
  let category = p.peek() is Some('w' | 'W' | 'd' | 'D' | 's' | 'S')
  match p.python_set_escape(ascii=flags.ascii, in_class=false) {
    Ok(set) =>
      self.chars(
        set.ranges,
        if category {
          python_default_flags
        } else {
          flags
        },
      )
    Err(message) => raise InvalidXmlPattern(message)
  }
}

///|
fn PyParse::group(
  self : PyParse,
  depth : Int32,
  flags : PyFlags,
) -> (PyNode, Int32) raise XmlPatternError {
  let p = self.cursor
  let mut scope = flags
  let previous = self.behind
  let kind : PyGroup = if p.peek() == Some('?') {
    p.index += 1
    match p.peek() {
      Some(':') => {
        p.index += 1
        Plain
      }
      Some('P') if p.peek(offset=1) == Some('<') => {
        p.index += 2
        let name = self.name('>')
        if self.names.contains(name) {
          raise InvalidXmlPattern("Duplicate Python group name")
        }
        let id = self.widths.length() + 1
        self.names[name] = id
        Capture(id)
      }
      Some('P') if p.peek(offset=1) == Some('=') => {
        p.index += 2
        return (self.reference(self.named_group(), flags), 1)
      }
      Some('(') => {
        p.index += 1
        ByCapture(self.condition())
      }
      Some('>') => {
        p.index += 1
        Atomic
      }
      Some('=' | '!' as direction) => {
        p.index += 1
        Look(direction == '=', false)
      }
      Some('<') if p.peek(offset=1) is Some('=' | '!' as direction) => {
        p.index += 2
        if previous is None {
          self.behind = Some(self.widths.length())
        }
        Look(direction == '=', true)
      }
      Some('i' | 's' | 'm' | 'x' | 'a' | 'u' | '-') => {
        scope = flags.scoped(p)
        Plain
      }
      _ => raise InvalidXmlPattern("Unsupported Python group or flag")
    }
  } else {
    Capture(self.widths.length() + 1)
  }
  if kind is Capture(_) {
    self.widths.push(None)
  }
  let (node, cost) = self.expression(depth + 1, scope)
  self.behind = previous
  if p.peek() != Some(')') {
    raise InvalidXmlPattern("Unclosed Python group")
  }
  p.index += 1
  match kind {
    Plain => (node, cost)
    Atomic => (Atomic(node), cost)
    Capture(id) => {
      self.widths[id - 1] = Some(node.fixed_width(self.widths))
      (Group(id, node), cost)
    }
    Look(positive, false) => (Look(positive, 0, node), cost)
    Look(positive, true) => {
      let width = node.fixed_width(self.widths)
      if width < 0L {
        raise InvalidXmlPattern(
          "Python lookbehind requires a fixed-width pattern",
        )
      }
      if width > 4_294_967_295L {
        raise InvalidXmlPattern("Python lookbehind is too wide")
      }
      // A distance larger than any accepted input never reaches the body.
      let offset = width.min(PythonMaxText.to_int64() + 1L).to_int()
      (Look(positive, offset, node), cost)
    }
    ByCapture(id) =>
      match node {
        Alt([yes, no]) => (Conditional(id, yes, no), cost)
        Alt(_) =>
          raise InvalidXmlPattern(
            "Python conditional has more than two branches",
          )
        _ => (Conditional(id, node, Seq([])), cost)
      }
  }
}

///|
fn PyParse::expression(
  self : PyParse,
  depth : Int32,
  flags : PyFlags,
) -> (PyNode, Int32) raise XmlPatternError {
  if depth > 64 {
    raise InvalidXmlPattern("Pattern group nesting exceeds 64")
  }
  let p = self.cursor
  let alternatives = []
  let mut branch : Array[PyNode] = []
  let mut cost = 0
  while true {
    p.python_trivia(flags.verbose)
    guard p.peek() is Some(c) && c != ')' else { break }
    // The reader's trailing $ is not part of the user's expansion budget.
    if depth == 0 && p.index + 1 == p.chars.length() {
      branch.push(Assert(End(false)))
      p.index += 1
      break
    }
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
    let assertion : PyAssertion? = match c {
      '^' => Some(BeginAnchor(flags.multiline))
      '$' => Some(End(flags.multiline))
      '\\' if p.peek() is Some('A' | 'Z' | 'b' | 'B' as mark) => {
        p.index += 1
        match mark {
          'A' => Some(BeginAnchor(false))
          'Z' => Some(StrictEnd)
          _ => Some(Boundary(mark == 'b', flags.ascii))
        }
      }
      _ => None
    }
    if assertion is Some(a) {
      branch.push(Assert(a))
      cost += 1
      continue
    }
    let (node, units) = match c {
      '(' => self.group(depth, flags)
      '[' =>
        (
          self.chars(
            p.python_class(insensitive=flags.insensitive, ascii=flags.ascii),
            python_default_flags,
          ),
          1,
        )
      '.' => {
        let set = if flags.dotall {
          unicode_scalar_ranges
        } else {
          [(0, 9), (11, 0x10FFFF)]
        }
        (self.chars(set, python_default_flags), 1)
      }
      '\\' => (self.slash(flags), 1)
      _ => (self.chars([(c.to_int(), c.to_int())], flags), 1)
    }
    p.python_trivia(flags.verbose)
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
  // Frictionless appends $ before compiling. Only the last top-level
  // alternative sees it, and a final unpaired backslash can escape it.
  let chars = source.to_array()
  chars.push('$')
  let state : PyParse = {
    cursor: {
      chars,
      index: 0,
      legacy_anchors: true,
      accept_blocks: false,
      rewrite: None,
    },
    widths: [],
    names: {},
    identifiers: {},
    max_condition: 0,
    behind: None,
    intervals: 0,
  }
  let (program, _) = state.expression(0, python_default_flags) catch {
    InvalidXmlPattern(message) => return Err(message)
  }
  if state.cursor.peek() != None {
    return Err("Unmatched closing parenthesis")
  }
  if state.max_condition > state.widths.length() {
    return Err("Unknown Python conditional group number")
  }
  Ok((program, state.widths.length()))
}
