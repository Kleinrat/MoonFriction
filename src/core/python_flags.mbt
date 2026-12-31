///|
// Scoped groups inherit their parent's flags. ASCII and Unicode override
// one another. Locale mode is not valid for Python str expressions.
priv struct PyFlags {
  insensitive : Bool
  ascii : Bool
  multiline : Bool
  dotall : Bool
  verbose : Bool
}

///|
let python_default_flags : PyFlags = {
  insensitive: false,
  ascii: false,
  multiline: false,
  dotall: false,
  verbose: false,
}

///|
fn PyFlags::scoped(
  self : PyFlags,
  p : XmlPatternParser,
) -> PyFlags raise XmlPatternError {
  let on = []
  let off = []
  let mut disabling = false
  while p.peek() is Some(c) && c != ':' {
    p.index += 1
    match c {
      '-' if !disabling => disabling = true
      'i' | 's' | 'm' | 'x' | 'a' | 'u' => {
        if disabling && (c == 'a' || c == 'u') {
          raise InvalidXmlPattern("Cannot turn off Python flags a or u")
        }
        let target = if disabling { off } else { on }
        if !target.contains(c) {
          target.push(c)
        }
      }
      ')' => raise InvalidXmlPattern("Python flags must be scoped with a colon")
      _ => raise InvalidXmlPattern("Unsupported Python group or flag")
    }
  }
  if p.peek() != Some(':') || (disabling && off.is_empty()) {
    raise InvalidXmlPattern("Incomplete Python scoped flag")
  }
  if (on.contains('a') && on.contains('u')) || on.any(c => off.contains(c)) {
    raise InvalidXmlPattern("Incompatible Python flags")
  }
  p.index += 1
  fn active(c : Char, inherited : Bool) -> Bool {
    on.contains(c) || (inherited && !off.contains(c))
  }
  {
    insensitive: active('i', self.insensitive),
    ascii: on.contains('a') || (self.ascii && !on.contains('u')),
    multiline: active('m', self.multiline),
    dotall: active('s', self.dotall),
    verbose: active('x', self.verbose),
  }
}

///|
// Skip only *between* tokens, including between an atom and its quantifier.
// A backslash quotes the next scalar even in a comment. Neither a class
// nor an escape calls this scanner. The *? and *+ suffixes stay indivisible.
fn XmlPatternParser::python_trivia(
  self : XmlPatternParser,
  verbose : Bool,
) -> Unit raise XmlPatternError {
  while self.peek() is Some(c) {
    if verbose && (c == ' ' || ('\t' <= c && c <= '\r')) {
      self.index += 1
      continue
    }
    let comment = c == '(' &&
      self.peek(offset=1) == Some('?') &&
      self.peek(offset=2) == Some('#')
    if !comment && !(verbose && c == '#') {
      break
    }
    self.index += if comment { 3 } else { 1 }
    let end = if comment { ')' } else { '\n' }
    while self.peek() is Some(ch) && ch != end {
      self.index += 1
      if ch == '\\' && self.peek() is Some(_) {
        self.index += 1
      }
    }
    if self.peek() == Some(end) {
      self.index += 1
    } else if comment {
      raise InvalidXmlPattern("Unclosed Python comment")
    }
  }
}
