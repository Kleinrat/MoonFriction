///|
#derive(Debug)
priv enum CountNode {
  Ranges(Array[(Int32, Int32)])
  Chain(Array[CountNode])
  Choice(Array[CountNode])
  Repeat(CountNode, Int32, Int32?)
  Begin
  End
  StrictEnd
}

///|
fn XmlPatternParser::xml_bounds(
  self : XmlPatternParser,
  large~ : Bool,
) -> (Int32, Int32?) raise XmlPatternError {
  match self.peek() {
    Some('{') => {
      self.index += 1
      let lower = self.quantity(large~)
      let upper = if self.peek() == Some(',') {
        self.index += 1
        if self.peek() == Some('}') {
          None
        } else {
          Some(self.quantity(large~))
        }
      } else {
        Some(lower)
      }
      if self.peek() != Some('}') || upper.unwrap_or(lower) < lower {
        raise InvalidXmlPattern("Invalid XML Schema repetition range")
      }
      self.index += 1
      (lower, upper)
    }
    Some('?' | '*' | '+' as op) => {
      self.index += 1
      (if op == '+' { 1 } else { 0 }, if op == '?' { Some(1) } else { None })
    }
    _ => (1, Some(1))
  }
}

///|
// A stack frame is one unfinished parenthesized expression. Never build
// copies of an atom for a large count or recurse on user nesting depth.
priv struct CountFrame {
  mut sequence : Array[CountNode]
  branches : Array[CountNode]
}

///|
fn CountFrame::branch(self : CountFrame) -> Unit {
  self.branches.push(
    if self.sequence.length() == 1 {
      self.sequence[0]
    } else {
      Chain(self.sequence)
    },
  )
  self.sequence = []
}

///|
fn CountFrame::finish(self : CountFrame) -> CountNode {
  self.branch()
  if self.branches.length() == 1 {
    self.branches[0]
  } else {
    Choice(self.branches)
  }
}

///|
fn XmlPatternParser::counted(
  self : XmlPatternParser,
) -> (CountNode, String) raise XmlPatternError {
  let python = self.legacy_anchors
  let portable = self.rewrite is Some(state) && state.edits is None
  let stack : Array[CountFrame] = []
  let mut current : CountFrame = { sequence: [], branches: [], }
  let mut wrap = false
  let mut remaining = XmlMaxPieces
  let out = StringBuilder()
  while self.peek() is Some(c) {
    if c == '?' ||
      c == '*' ||
      c == '+' ||
      (python && self.python_count()) ||
      (!python && (c == '{' || c == '}' || c == ']')) {
      raise InvalidXmlPattern("Unexpected pattern operator")
    }
    self.index += 1
    if c == '|' {
      if stack.is_empty() {
        wrap = portable
        if python {
          // re.match("^" + pattern + "$") only appends $ to the last branch.
          current.sequence.push(Repeat(Ranges(unicode_scalar_ranges), 0, None))
        }
      }
      current.branch()
      if portable {
        out.write_char('|')
      }
      continue
    }
    if c == '(' {
      if python && self.peek() == Some('?') {
        if self.peek(offset=1) != Some(':') {
          raise InvalidXmlPattern(PythonNeedsProgram)
        }
        self.index += 2
      }
      stack.push(current)
      current = { sequence: [], branches: [], }
      if portable {
        out.write_char('(')
      }
      continue
    }
    if python {
      match c {
        '^' | '$' => {
          current.sequence.push(if c == '^' { Begin } else { End })
          continue
        }
        '\\' if self.peek() is Some('A' | 'Z' as mark) => {
          self.index += 1
          current.sequence.push(if mark == 'A' { Begin } else { StrictEnd })
          continue
        }
        '\\' => {
          let octal = self.peek() is Some('0'..<='7') &&
            self.peek(offset=1) is Some('0'..<='7') &&
            self.peek(offset=2) is Some('0'..<='7')
          if self.peek() is Some('b' | 'B') ||
            (stack.is_empty() && self.peek() == None) ||
            (!octal && self.peek() is Some('1'..<='9')) {
            raise InvalidXmlPattern(PythonNeedsProgram)
          }
        }
        _ => ()
      }
    }
    let atom : CountNode = if c == ')' {
      guard stack.pop() is Some(parent) else {
        raise InvalidXmlPattern("Unmatched closing parenthesis")
      }
      let child = current.finish()
      current = parent
      if portable {
        out.write_char(')')
      }
      child
    } else {
      let ranges = match c {
        '[' if python => self.python_class()
        '[' =>
          match self.character_class() {
            Ok(set) => set
            Err(message) => raise InvalidXmlPattern(message)
          }
        '\\' =>
          match self.escape() {
            Ok(set) => set.ranges
            Err(message) => raise InvalidXmlPattern(message)
          }
        '.' =>
          subtract_ranges(
            unicode_scalar_ranges,
            if python {
              [(10, 10)]
            } else {
              [(10, 10), (13, 13)]
            },
          )
        _ => xml_scalar(c).ranges
      }
      remaining -= ranges.length()
      if remaining < 0 {
        raise InvalidXmlPattern(
          "Pattern character sets exceed the range budget",
        )
      }
      if portable {
        match c {
          '[' | '\\' | '.' | '^' | '$' => write_portable_set(out, ranges)
          _ => out.write_char(c)
        }
      }
      Ranges(ranges)
    }
    let (lower, upper) = if python {
      let (lo, hi, preference) = self.python_repeat(large=true)
      if preference == 'p' {
        raise InvalidXmlPattern(PythonNeedsProgram)
      }
      (lo, hi)
    } else {
      self.xml_bounds(large=true)
    }
    if portable {
      append_xml_repeat(out, "", lower, upper, split=false)
    }
    current.sequence.push(
      if lower == 1 && upper == Some(1) {
        atom
      } else {
        Repeat(atom, lower, upper)
      },
    )
  }
  if !stack.is_empty() {
    raise InvalidXmlPattern("Unclosed pattern group")
  }
  (
    current.finish(),
    if wrap {
      "(" + out.to_string() + ")"
    } else {
      out.to_string()
    },
  )
}
