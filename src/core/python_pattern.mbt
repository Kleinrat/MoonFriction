///|
// Only this signal selects the ordered interpreter. Ordinary syntax and
// limit errors from the regular fast path are returned to the caller.
const PythonNeedsProgram = "Python pattern requires ordered evaluation"

///|
// Python 3.12 str classes. Keep XML property escapes on their pinned UCD;
// only the six Python shorthands use the compatibility delta.
fn python_ranges(kind : Char) -> Array[(Int32, Int32)] {
  let ranges = []
  let excluded = []
  match kind {
    'w' | 'W' => {
      ranges.push((95, 95))
      for category, encoded in unicode_categories {
        if category.has_prefix("L") || category.has_prefix("N") {
          decode_ranges(encoded, ranges)
        }
      }
      decode_ranges(python_word_exclusions, excluded)
    }
    'd' | 'D' => {
      decode_ranges(unicode_categories.get("Nd").unwrap(), ranges)
      decode_ranges(python_digit_exclusions, excluded)
    }
    _ => decode_ranges(python_spaces, ranges)
  }
  let base = subtract_ranges(normalize_ranges(ranges), excluded)
  if ['W', 'S', 'D'].contains(kind) {
    subtract_ranges(unicode_scalar_ranges, base)
  } else {
    base
  }
}

///|
fn XmlPatternParser::python_hex(
  self : XmlPatternParser,
  n : Int32,
) -> Result[XmlCharacterSet, String] {
  let mut code = 0
  for _ in 0..<n {
    guard self.peek() is Some(c) else {
      return Err("Incomplete Python hexadecimal escape")
    }
    let digit = match c {
      '0'..<='9' => c.to_int() - 48
      'a'..<='f' => c.to_int() - 87
      'A'..<='F' => c.to_int() - 55
      _ => return Err("Invalid Python hexadecimal escape")
    }
    self.index += 1
    code = code * 16 + digit
    if code > 0x10FFFF {
      return Err("Python escape exceeds Unicode range")
    }
  }
  guard code.to_char() is Some(c) && !(0xD800 <= code && code <= 0xDFFF) else {
    return Err("Python escape is not a Unicode scalar")
  }
  Ok(xml_scalar(c))
}

///|
// None delegates the existing XML extensions and common escapes. Other
// ASCII letter/number escapes must not turn into unchecked literals.
fn XmlPatternParser::python_escape(
  self : XmlPatternParser,
  c : Char,
  in_class~ : Bool,
) -> Result[XmlCharacterSet, String]? {
  match c {
    'w' | 'W' | 'd' | 'D' | 's' | 'S' =>
      Some(Ok({ ranges: python_ranges(c), scalar: None, }))
    'i' | 'I' | 'c' | 'C' | 'p' | 'P' | 'n' | 'r' | 't' => None
    'a' => Some(Ok(xml_scalar('\u{7}')))
    'b' if in_class => Some(Ok(xml_scalar('\u{8}')))
    'v' => Some(Ok(xml_scalar('\u{B}')))
    'f' => Some(Ok(xml_scalar('\u{C}')))
    'x' => Some(self.python_hex(2))
    'u' => Some(self.python_hex(4))
    'U' => Some(self.python_hex(8))
    '0'..<='7' => {
      let mut code = c.to_int() - 48
      let mut digits = 1
      while digits < 3 && self.peek() is Some(d) && d >= '0' && d <= '7' {
        code = code * 8 + d.to_int() - 48
        self.index += 1
        digits += 1
      }
      if !in_class && c != '0' && digits < 3 {
        return Some(Err("Backreferences are unsupported in Python patterns"))
      }
      if code > 255 {
        return Some(Err("Python octal escape exceeds 0o377"))
      }
      Some(Ok(xml_scalar(code.to_char().unwrap())))
    }
    'a'..<='z' | 'A'..<='Z' | '8' | '9' =>
      Some(Err("Unsupported Python pattern escape: \\" + c.to_string()))
    _ => Some(Ok(xml_scalar(c)))
  }
}

///|
// An incomplete brace expression is literal in Python. Decide the syntax
// before parsing the integer, so a long non-count cannot overflow.
fn XmlPatternParser::python_count(self : XmlPatternParser) -> Bool {
  if self.peek() != Some('{') {
    return false
  }
  let mut offset = 1
  while self.peek(offset~) is Some(c) && c >= '0' && c <= '9' {
    offset += 1
  }
  if self.peek(offset~) == Some(',') {
    offset += 1
    while self.peek(offset~) is Some(c) && c >= '0' && c <= '9' {
      offset += 1
    }
  }
  offset > 1 && self.peek(offset~) == Some('}')
}

///|
fn XmlPatternParser::python_repeat(
  self : XmlPatternParser,
  large~ : Bool = false,
) -> (Int32, Int32?, Char) raise XmlPatternError {
  let bounds = match self.peek() {
    Some('?' | '+' | '*' as c) => {
      self.index += 1
      (if c == '+' { 1 } else { 0 }, if c == '?' { Some(1) } else { None })
    }
    Some('{') if self.python_count() => {
      self.index += 1
      let lower = if self.peek() == Some(',') {
        0
      } else {
        self.quantity(large~)
      }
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
      if upper.unwrap_or(lower) < lower {
        raise InvalidXmlPattern("Invalid Python repetition range")
      }
      self.index += 1
      (lower, upper)
    }
    _ => return (1, Some(1), 'g')
  }
  let preference = match self.peek() {
    Some('?' | '+' as modif) => {
      self.index += 1
      if modif == '?' {
        'l'
      } else {
        'p'
      }
    }
    _ => 'g'
  }
  (bounds.0, bounds.1, preference)
}

///|
fn XmlPatternParser::python_bounds(
  self : XmlPatternParser,
) -> (Int32, Int32?) raise XmlPatternError {
  let (lower, upper, preference) = self.python_repeat()
  if preference == 'p' {
    raise InvalidXmlPattern(PythonNeedsProgram)
  }
  (lower, upper)
}

///|
// The ASCII flag only restricts Python shorthands. It does not reject
// a non-ASCII literal, or change an explicit range or XML property.
fn XmlPatternParser::python_set_escape(
  self : XmlPatternParser,
  ascii~ : Bool,
  in_class~ : Bool,
) -> Result[XmlCharacterSet, String] {
  if ascii && self.peek() is Some('w' | 'W' | 'd' | 'D' | 's' | 'S' as c) {
    self.index += 1
    let positive = match c {
      'd' | 'D' => [(48, 57)]
      'w' | 'W' => python_ascii_words
      _ => [(9, 13), (32, 32)]
    }
    let ranges = match c {
      'D' | 'W' | 'S' => subtract_ranges(unicode_scalar_ranges, positive)
      _ => positive
    }
    return Ok({ ranges, scalar: None, })
  }
  self.escape(in_class~)
}

///|
fn XmlPatternParser::python_class_atom(
  self : XmlPatternParser,
  ascii : Bool,
) -> XmlCharacterSet raise XmlPatternError {
  guard self.peek() is Some(c) else {
    raise InvalidXmlPattern("Unclosed Python class")
  }
  self.index += 1
  if c != '\\' {
    return xml_scalar(c)
  }
  match self.python_set_escape(ascii~, in_class=true) {
    Ok(value) => value
    Err(message) => raise InvalidXmlPattern(message)
  }
}

///|
// CPython closes at the first non-initial ]. Even a valid XSD subtraction
// can compile there with a very different meaning. Only retain the legacy
// XML-only extension on a range error at -[ (no Python verdict).
fn XmlPatternParser::python_class(
  self : XmlPatternParser,
  insensitive~ : Bool = false,
  ascii~ : Bool = false,
) -> Array[(Int32, Int32)] raise XmlPatternError {
  let start = self.index
  let negated = self.peek() == Some('^')
  if negated {
    self.index += 1
  }
  let ranges = []
  let categories = []
  let mut first = true
  while self.peek() is Some(c) && (c != ']' || first) {
    first = false
    let category = insensitive &&
      c == '\\' &&
      self.peek(offset=1) is Some('w' | 'W' | 'd' | 'D' | 's' | 'S')
    let a = self.python_class_atom(ascii)
    if self.peek() == Some('-') && self.peek(offset=1) != Some(']') {
      self.index += 1
      let bracket = self.peek() == Some('[')
      let b = self.python_class_atom(ascii)
      guard a.scalar is Some(lo) && b.scalar is Some(hi) && lo <= hi else {
        if bracket && !insensitive {
          self.index = start
          if self.character_class() is Ok(extended) {
            return extended
          }
        }
        raise InvalidXmlPattern("Invalid Python character range")
      }
      ranges.push((lo, hi))
    } else {
      // IGNORECASE expands literals and ranges, not category escapes.
      // For instance U+0345 folds to a word letter but is not itself \w.
      let target = if category { categories } else { ranges }
      for interval in a.ranges {
        target.push(interval)
      }
    }
    if ranges.length() + categories.length() > XmlMaxPieces {
      raise InvalidXmlPattern("Pattern exceeds the expansion budget")
    }
  }
  if self.peek() != Some(']') || first {
    raise InvalidXmlPattern("Empty or unclosed Python character class")
  }
  self.index += 1
  let base = if insensitive {
    let folded = python_case_ranges(ranges, ascii~)
    if categories.is_empty() {
      folded
    } else {
      normalize_ranges(folded + categories)
    }
  } else {
    normalize_ranges(ranges)
  }
  if negated {
    subtract_ranges(unicode_scalar_ranges, base)
  } else {
    base
  }
}

///|
fn python_set(
  result : Result[Array[(Int32, Int32)], String],
) -> PythonPattern raise XmlPatternError {
  guard result is Ok(ranges) else {
    raise InvalidXmlPattern(result.unwrap_err())
  }
  let out = StringBuilder()
  write_regex_set(out, ranges)
  let raw = @string.Regex(out.to_string()[:]) catch {
    _ => raise InvalidXmlPattern("Unsupported Python character class")
  }
  PythonPattern::character(
    raw,
    ranges.any(pair => pair.0 <= 10 && 10 <= pair.1),
  )
}

///|
fn XmlPatternParser::python_expression(
  self : XmlPatternParser,
  depth : Int32,
) -> PythonPattern raise XmlPatternError {
  if depth > 64 {
    raise InvalidXmlPattern("Pattern group nesting exceeds 64")
  }
  let alternatives = []
  let branch = []
  let mut cost = 0
  while self.peek() is Some(c) && c != ')' {
    // These assertions are already provided by the reader. Avoid
    // duplicating the full final branch just to check the last LF.
    if depth == 0 &&
      (
        (c == '^' && self.index == 0) ||
        (c == '$' && self.peek(offset=1) == None)
      ) {
      self.index += 1
      continue
    }
    if cost >= XmlMaxPieces {
      raise InvalidXmlPattern("Pattern exceeds the expansion budget")
    }
    if c == '|' {
      self.index += 1
      alternatives.push(python_fold(branch, alternate=false))
      branch.clear()
      cost += 1
      continue
    }
    if c == '?' || c == '+' || c == '*' || self.python_count() {
      raise InvalidXmlPattern("Unexpected Python repetition operator")
    }
    self.index += 1
    // An assertion is not a quantifiable Python atom.
    let assertion = match c {
      '^' | '$' => Some(c)
      '\\' if self.peek() is Some('A' | 'Z' as a) => {
        self.index += 1
        Some(a)
      }
      _ => None
    }
    if assertion is Some(a) {
      branch.push(PythonPattern::assertion(a))
      cost += 1
      continue
    }
    let atom = match c {
      '[' => python_set(Ok(self.python_class()))
      '\\' => {
        let octal = self.peek() is Some('0'..<='7') &&
          self.peek(offset=1) is Some('0'..<='7') &&
          self.peek(offset=2) is Some('0'..<='7')
        if (depth == 0 && self.peek() == None) ||
          self.peek() is Some('b' | 'B') ||
          (!octal && self.peek() is Some('1'..<='9')) {
          raise InvalidXmlPattern(PythonNeedsProgram)
        }
        python_set(self.escape().map(set => set.ranges))
      }
      '.' => PythonPattern::character(re"[^\n]", false)
      '(' => {
        if self.peek() == Some('?') {
          if self.peek(offset=1) != Some(':') {
            raise InvalidXmlPattern(PythonNeedsProgram)
          }
          self.index += 2
        }
        let grouped = self.python_expression(depth + 1)
        if self.peek() != Some(')') {
          raise InvalidXmlPattern("Unclosed Python group")
        }
        self.index += 1
        grouped
      }
      _ =>
        PythonPattern::character(
          @string.Regex::string(c.to_string()[:]),
          c == '\n',
        )
    }
    let (lower, upper) = self.python_bounds()
    let counted = atom.quantified(lower, upper)
    cost += counted.raw.cost
    branch.push(counted)
  }
  // Frictionless calls re.compile("^" + pattern + "$").match(value).
  // Thus an ungrouped first alternative may match a prefix, but all
  // alternatives start at offset zero and only the last has the extra $.
  let last = python_fold(branch, alternate=false)
  if depth == 0 {
    alternatives.push({
      ..last,
      raw: { ..last.raw, regex: last.raw.regex + re"\n?$", },
    })
  } else {
    alternatives.push(last)
  }
  python_fold(alternatives, alternate=true)
}

///|
fn XmlPatternParser::python_pattern(
  self : XmlPatternParser,
) -> Result[@string.Regex, String] {
  let pattern = self.python_expression(0) catch {
    InvalidXmlPattern(message) => return Err(message)
  }
  if self.peek() != None {
    return Err("Unmatched closing parenthesis")
  }
  let mut total = pattern.raw.cost
  for route in [pattern.pending, pattern.consumed] {
    if route is Some(part) {
      total += part.cost + 2
    }
  }
  if total > XmlMaxPieces {
    return Err("Pattern exceeds the expansion budget")
  }
  Ok(re"^" + pattern.finish())
}
