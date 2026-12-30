///|
priv struct XmlPatternParser {
  chars : Array[Char]
  mut index : Int32
  legacy_anchors : Bool
  rewrite : XmlPatternRewrite?
}

///|
priv struct XmlCharacterSet {
  ranges : Array[(Int32, Int32)]
  scalar : Int32?
}

///|
fn XmlPatternParser::peek(
  self : XmlPatternParser,
  offset~ : Int32 = 0,
) -> Char? {
  self.chars.get(self.index + offset)
}

///|
fn normalize_ranges(ranges : Array[(Int32, Int32)]) -> Array[(Int32, Int32)] {
  ranges.sort_by((a, b) => a.0.compare(b.0))
  let result = []
  for (lo, hi) in ranges {
    if result.last() is Some((start, end)) && lo <= end + 1 {
      result[result.length() - 1] = (start, end.max(hi))
    } else {
      result.push((lo, hi))
    }
  }
  result
}

///|
fn subtract_ranges(
  base : Array[(Int32, Int32)],
  excluded : Array[(Int32, Int32)],
) -> Array[(Int32, Int32)] {
  let result = []
  let mut first = 0
  for (lo, hi) in base {
    while first < excluded.length() && excluded[first].1 < lo {
      first += 1
    }
    let mut position = lo
    for index = first; index < excluded.length(); index = index + 1 {
      let (below, above) = excluded[index]
      if below > hi {
        break
      }
      if below > position {
        result.push((position, below - 1))
      }
      position = position.max(above + 1)
      if position > hi {
        break
      }
    }
    if position <= hi {
      result.push((position, hi))
    }
  }
  result
}

///|
let unicode_scalar_ranges : Array[(Int32, Int32)] = [
  (0, 0xD7FF),
  (0xE000, 0x10FFFF),
]

///|
let xml_name_start : Array[(Int32, Int32)] = [
  (0x3A, 0x3A),
  (0x41, 0x5A),
  (0x5F, 0x5F),
  (0x61, 0x7A),
  (0xC0, 0xD6),
  (0xD8, 0xF6),
  (0xF8, 0x2FF),
  (0x370, 0x37D),
  (0x37F, 0x1FFF),
  (0x200C, 0x200D),
  (0x2070, 0x218F),
  (0x2C00, 0x2FEF),
  (0x3001, 0xD7FF),
  (0xF900, 0xFDCF),
  (0xFDF0, 0xFFFD),
  (0x10000, 0xEFFFF),
]

///|
fn decode_ranges(encoded : String, result : Array[(Int32, Int32)]) -> Unit {
  for entry in encoded.split(" ") {
    let endpoints = entry.split("-").collect()
    let left = @string.parse_int(endpoints[0].to_owned(), radix=16) catch {
      _ => abort("Invalid generated Unicode range")
    }
    let right = if endpoints.length() == 1 {
      left
    } else {
      @string.parse_int(endpoints[1].to_owned(), radix=16) catch {
        _ => abort("Invalid generated Unicode range")
      }
    }
    result.push((left, right))
  }
}

///|
fn unicode_block_key(name : StringView) -> String {
  if !name.iter().all(c => c.is_ascii()) {
    return ""
  }
  String::from_iter(name.iter().filter(c => ![' ', '_', '-'].contains(c))).to_lower()
}

///|
// A suggested spelling must name exactly the same UCD block. Never guess
// the intended range of a typo, particularly inside a negative class.
fn xml_block_error(name : String) -> String {
  let message = "Invalid XML Schema Unicode block name: " + name
  match canonical_xml_block(name) {
    Some(canonical) => message + ". Use " + canonical
    None => message
  }
}

///|
fn unicode_property(name : String) -> Result[Array[(Int32, Int32)], String] {
  let ranges = []
  if name.has_prefix("Is") {
    let key = unicode_block_key(name[2:])
    guard unicode_blocks.get(key) is Some(encoded) else {
      return Err("Unknown Unicode block: " + name)
    }
    decode_ranges(encoded, ranges)
  } else if name.length() == 1 &&
    ["L", "M", "N", "P", "Z", "S", "C"].contains(name) {
    for category, encoded in unicode_categories {
      if category.has_prefix(name) {
        decode_ranges(encoded, ranges)
      }
    }
  } else {
    guard unicode_categories.get(name) is Some(encoded) else {
      return Err("Unknown Unicode category: " + name)
    }
    decode_ranges(encoded, ranges)
  }
  Ok(subtract_ranges(normalize_ranges(ranges), [(0xD800, 0xDFFF)]))
}

///|
fn xml_scalar(character : Char) -> XmlCharacterSet {
  let code = character.to_int()
  { ranges: [(code, code)], scalar: Some(code), }
}

///|
fn XmlPatternParser::escape(
  self : XmlPatternParser,
  in_class~ : Bool = false,
) -> Result[XmlCharacterSet, String] {
  guard self.peek() is Some(character) else {
    return Err("Incomplete pattern escape")
  }
  self.index += 1
  if self.legacy_anchors {
    match self.python_escape(character, in_class~) {
      Some(result) => return result
      None => ()
    }
  }
  if ['\\', '|', '.', '-', '^', '?', '*', '+', '{', '}', '(', ')', '[', ']'].contains(
      character,
    ) {
    return Ok(xml_scalar(character))
  }
  match character {
    'n' => return Ok(xml_scalar('\n'))
    'r' => return Ok(xml_scalar('\r'))
    't' => return Ok(xml_scalar('\t'))
    _ => ()
  }
  let ranges = match character {
    'i' | 'I' => xml_name_start
    'c' | 'C' =>
      normalize_ranges(
        xml_name_start +
        [
          (0x2D, 0x2E),
          (0x30, 0x39),
          (0xB7, 0xB7),
          (0x300, 0x36F),
          (0x203F, 0x2040),
        ],
      )
    's' | 'S' => [(9, 10), (13, 13), (32, 32)]
    'd' | 'D' =>
      match unicode_property("Nd") {
        Ok(ranges) => ranges
        Err(message) => return Err(message)
      }
    'w' | 'W' => {
      let exclusions = []
      for category, encoded in unicode_categories {
        if category.has_prefix("P") ||
          category.has_prefix("Z") ||
          category.has_prefix("C") {
          decode_ranges(encoded, exclusions)
        }
      }
      subtract_ranges(unicode_scalar_ranges, normalize_ranges(exclusions))
    }
    'p' | 'P' => {
      if self.peek() != Some('{') {
        return Err("Unicode properties need braces")
      }
      self.index += 1
      let start = self.index
      let property = StringBuilder()
      while self.peek() is Some(c) && c != '}' {
        property.write_char(c)
        self.index += 1
      }
      if self.peek() != Some('}') {
        return Err("Unclosed Unicode property")
      }
      self.index += 1
      let name = property.to_string()
      if name == "Cs" {
        return Err("XML Schema excludes surrogate characters")
      }
      if !self.legacy_anchors &&
        name.has_prefix("Is") &&
        !xml_unicode_blocks.contains(name[2:].to_owned()) {
        guard self.rewrite is Some(state) &&
          state.normalize_blocks &&
          canonical_xml_block(name) is Some(canonical) else {
          return Err(xml_block_error(name))
        }
        if state.edits is Some(edits) {
          edits.push((start, self.index - 1, canonical))
        }
      }
      match unicode_property(name) {
        Ok(ranges) if ranges.is_empty() =>
          return Err("Non-scalar Unicode block: " + name)
        Ok(ranges) => ranges
        Err(message) => return Err(message)
      }
    }
    _ => return Err("Unsupported XML Schema pattern escape")
  }
  // Bound cumulative Unicode expansion even inside a single nested class.
  if self.rewrite is Some(state) {
    state.remaining_ranges -= ranges.length()
    if state.remaining_ranges < 0 {
      return Err("Pattern character sets exceed the rewrite budget")
    }
  }
  let negated = ['I', 'C', 'S', 'D', 'W', 'P'].contains(character)
  Ok({
    ranges: if negated {
      subtract_ranges(unicode_scalar_ranges, ranges)
    } else {
      ranges
    },
    scalar: None,
  })
}

///|
fn XmlPatternParser::class_atom(
  self : XmlPatternParser,
) -> Result[XmlCharacterSet, String] {
  guard self.peek() is Some(character) else {
    return Err("Unclosed character class")
  }
  self.index += 1
  match character {
    '\\' => self.escape(in_class=true)
    ']' if self.legacy_anchors => Ok(xml_scalar(character))
    '[' | ']' => Err("Unescaped bracket in character class")
    _ => Ok(xml_scalar(character))
  }
}

///|
fn XmlPatternParser::character_class(
  self : XmlPatternParser,
  depth : Int32,
) -> Result[Array[(Int32, Int32)], String] {
  if depth == 64 {
    return Err("Character class nesting exceeds 64")
  }
  let negated = self.peek() == Some('^')
  if negated {
    self.index += 1
  }
  let ranges = []
  let mut saw_atom = false
  while self.peek() is Some(character) &&
        (character != ']' || (!saw_atom && self.legacy_anchors)) {
    if character == '-' && self.peek(offset=1) == Some('[') {
      if !saw_atom {
        return Err("Character class subtraction needs a base set")
      }
      self.index += 2
      let excluded = match self.character_class(depth + 1) {
        Ok(value) => value
        Err(message) => return Err(message)
      }
      if self.peek() != Some(']') {
        return Err("Subtraction must be the last part of a character class")
      }
      self.index += 1
      let base = normalize_ranges(ranges)
      return Ok(
        subtract_ranges(
          if negated {
            subtract_ranges(unicode_scalar_ranges, base)
          } else {
            base
          },
          excluded,
        ),
      )
    }
    if !self.legacy_anchors &&
      character == '-' &&
      saw_atom &&
      self.peek(offset=1) != Some(']') &&
      !(self.peek(offset=1) == Some('-') && self.peek(offset=2) == Some('[')) {
      return Err("Escape a literal hyphen inside a character class")
    }
    saw_atom = true
    let first = match self.class_atom() {
      Ok(value) => value
      Err(message) => return Err(message)
    }
    if self.peek() == Some('-') &&
      self.peek(offset=1) != Some(']') &&
      self.peek(offset=1) != Some('[') &&
      !(self.peek(offset=1) == Some('-') && self.peek(offset=2) == Some('[')) {
      // A raw dash may finish the base set before subtraction, but it
      // cannot be either endpoint of a range (XSD Part 2, G.4.1).
      if !self.legacy_anchors &&
        (character == '-' || self.peek(offset=1) == Some('-')) {
        return Err("Escape a hyphen used as a range endpoint")
      }
      self.index += 1
      let second = match self.class_atom() {
        Ok(value) => value
        Err(message) => return Err(message)
      }
      guard first.scalar is Some(low) &&
        second.scalar is Some(high) &&
        low <= high else {
        return Err("Invalid character range")
      }
      ranges.push((low, high))
    } else {
      for interval in first.ranges {
        ranges.push(interval)
      }
    }
  }
  if self.peek() != Some(']') || !saw_atom {
    return Err("Empty or unclosed character class")
  }
  self.index += 1
  let base = normalize_ranges(ranges)
  Ok(if negated { subtract_ranges(unicode_scalar_ranges, base) } else { base })
}

///|
fn write_regex_point(output : StringBuilder, code : Int32) -> Unit {
  output.write_string("\\u{")
  output.write_string(code.to_string(radix=16))
  output.write_char('}')
}

///|
fn write_regex_set(
  output : StringBuilder,
  ranges : Array[(Int32, Int32)],
) -> Unit {
  if ranges.is_empty() {
    // Empty sets cannot be written as an empty character class in this backend.
    output.write_string("(?:\\b\\B)")
    return
  }
  output.write_char('[')
  for (lo, hi) in ranges {
    write_regex_point(output, lo)
    if lo != hi {
      output.write_char('-')
      write_regex_point(output, hi)
    }
  }
  output.write_char(']')
}

///|
priv suberror XmlPatternError {
  InvalidXmlPattern(String)
}

///|
// Bound the work of the underlying NFA, including products of nested counts.
// The regex backend limits each count in the surface syntax to 256.
const XmlMaxPieces = 65536

///|
fn XmlPatternParser::quantity(
  self : XmlPatternParser,
) -> Int32 raise XmlPatternError {
  let start = self.index
  let mut result = 0
  while self.peek() is Some(c) && c >= '0' && c <= '9' {
    result = result * 10 + (c.to_int() - '0'.to_int())
    if result > XmlMaxPieces {
      raise InvalidXmlPattern("Pattern repetition exceeds the expansion budget")
    }
    self.index += 1
  }
  if self.index == start {
    raise InvalidXmlPattern("Expected a repetition count")
  }
  result
}

///|
// Split only at complete atoms. Concatenated optional ranges cover every
// length between min and max, including when the atom is a group or a set.
fn append_xml_repeat(
  out : StringBuilder,
  atom : String,
  lower : Int32,
  upper : Int32?,
  split~ : Bool,
) -> Unit {
  // Decimal output avoids Python's integer string length limit on padded
  // counts. Only the internal regex backend needs counts split at 256.
  if !split || (lower <= 256 && upper.unwrap_or(0) <= 256) {
    out.write_string(atom)
    match upper {
      None if lower == 0 => out.write_char('*')
      None if lower == 1 => out.write_char('+')
      None => out.write_string("{\{lower},}")
      Some(1) if lower == 0 => out.write_char('?')
      Some(1) if lower == 1 => ()
      Some(n) if lower == n => out.write_string("{\{n}}")
      Some(n) => out.write_string("{\{lower},\{n}}")
    }
    return
  }
  let mut required = lower
  while required > 0 {
    let n = required.min(256)
    out.write_string(atom)
    out.write_string("{\{n}}")
    required -= n
  }
  if upper is Some(limit) {
    let mut optional = limit - lower
    while optional > 0 {
      let n = optional.min(256)
      out.write_string(atom)
      out.write_string("{0,\{n}}")
      optional -= n
    }
  } else {
    out.write_string(atom)
    out.write_char('*')
  }
}

///|
// XML Schema Part 2, Appendix F: parse one atom before looking for its
// single quantifier. Escapes and class contents never act as operators here.
fn XmlPatternParser::expression(
  self : XmlPatternParser,
  depth : Int32,
) -> (String, Int32) raise XmlPatternError {
  if depth > 64 {
    raise InvalidXmlPattern("Pattern group nesting exceeds 64")
  }
  let out = StringBuilder()
  let piece = StringBuilder()
  let portable = self.rewrite is Some(state) && state.edits is None
  let mut wrap = false
  if self.rewrite is Some(state) {
    state.max_depth = state.max_depth.max(depth)
  }
  let mut cost = 0
  while self.peek() is Some(character) && character != ')' {
    self.index += 1
    if character == '|' {
      if cost >= XmlMaxPieces {
        raise InvalidXmlPattern("Pattern exceeds the expansion budget")
      }
      if portable && depth == 0 {
        wrap = true
      }
      out.write_char('|')
      cost += 1
      continue
    }
    piece.reset()
    let mut units = 1
    match character {
      '[' =>
        match self.character_class(0) {
          Ok(ranges) => self.write_set(piece, ranges)
          Err(message) => raise InvalidXmlPattern(message)
        }
      '\\' =>
        match self.escape() {
          Ok(chars) => self.write_set(piece, chars.ranges)
          Err(message) => raise InvalidXmlPattern(message)
        }
      '.' =>
        self.write_set(
          piece,
          subtract_ranges(unicode_scalar_ranges, [(10, 10), (13, 13)]),
        )
      '(' => {
        let (inner, count) = self.expression(depth + 1)
        if self.peek() != Some(')') {
          raise InvalidXmlPattern("Unclosed XML Schema group")
        }
        self.index += 1
        piece.write_string(if portable { "(" } else { "(?:" })
        piece.write_string(inner)
        piece.write_char(')')
        units = count.max(1)
      }
      '^' | '$' =>
        if portable {
          write_portable_set(piece, xml_scalar(character).ranges)
        } else {
          write_regex_point(piece, character.to_int())
        }
      '?' | '*' | '+' | '{' | '}' | ']' =>
        raise InvalidXmlPattern("Unexpected XML Schema pattern operator")
      _ => piece.write_char(character)
    }
    let (lower, upper) = match self.peek() {
      Some('{') => {
        self.index += 1
        let lower = self.quantity()
        let upper = if self.peek() == Some(',') {
          self.index += 1
          if self.peek() == Some('}') {
            None
          } else {
            Some(self.quantity())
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
    let copies = upper.unwrap_or(lower + 1).max(1)
    if copies > (XmlMaxPieces - cost) / units {
      raise InvalidXmlPattern("Pattern exceeds the expansion budget")
    }
    cost += units * copies
    if portable || self.rewrite is None {
      append_xml_repeat(out, piece.to_string(), lower, upper, split=!portable)
    }
  }
  if wrap && self.rewrite is Some(state) {
    if state.max_depth >= 64 {
      raise InvalidXmlPattern(
        "Grouping portable alternatives exceeds 64 levels",
      )
    }
    return ("(" + out.to_string() + ")", cost)
  }
  (out.to_string(), cost)
}

///|
fn compile_xml_schema_regex(
  source : String,
  legacy_anchors~ : Bool,
) -> Result[@string.Regex, String] {
  let chars = source.to_array()
  let parser : XmlPatternParser = {
    chars,
    index: 0,
    legacy_anchors,
    rewrite: None,
  }
  if legacy_anchors {
    return parser.python_pattern()
  }
  let (expression, _) = parser.expression(0) catch {
    InvalidXmlPattern(message) => return Err(message)
  }
  if parser.peek() != None {
    return Err("Unmatched closing parenthesis")
  }
  let regex = @string.Regex(expression[:]) catch {
    _ => return Err("Invalid or unsupported XML Schema pattern")
  }
  // Apply whole-value matching outside the user's expression. In particular
  // these are assertions even when the input starts or ends with a literal.
  Ok(re"^" + regex + re"$")
}
