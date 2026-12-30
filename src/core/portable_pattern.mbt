///|
/// Validate an XML Schema pattern and normalize only recognized Unicode block
/// aliases. The parser records edits on property tokens, never on literal text.
pub fn canonical_pattern(source : String) -> Result[String, String] {
  rewrite_xml_pattern(source, normalize_blocks=true, canonical=true)
}

///|
/// Convert the supported XML Schema grammar to a shared whole-value pattern
/// body for Table Schema JSON and Python re.fullmatch on Unicode scalar text.
/// No anchors are included. In particular, Python's $ also accepts a final LF.
/// Classes can contain raw control characters and must be serialized as JSON.
pub fn portable_pattern(
  source : String,
  normalize_blocks~ : Bool = false,
) -> Result[String, String] {
  rewrite_xml_pattern(source, normalize_blocks~, canonical=false)
}

///|
priv struct XmlPatternRewrite {
  normalize_blocks : Bool
  edits : Array[(Int32, Int32, String)]?
  mut remaining_ranges : Int32
  mut max_depth : Int32
}

///|
fn rewrite_xml_pattern(
  source : String,
  normalize_blocks~ : Bool,
  canonical~ : Bool,
) -> Result[String, String] {
  if source.length() > XmlMaxPieces {
    return Err("Pattern source exceeds the rewrite budget")
  }
  let rewrite : XmlPatternRewrite = {
    normalize_blocks,
    edits: if canonical {
      Some([])
    } else {
      None
    },
    remaining_ranges: XmlMaxPieces,
    max_depth: 0,
  }
  let chars = source.to_array()
  let parser : XmlPatternParser = {
    chars,
    index: 0,
    legacy_anchors: false,
    rewrite: Some(rewrite),
  }
  let (body, _) = parser.expression(0) catch {
    InvalidXmlPattern(message) => return Err(message)
  }
  if parser.peek() != None {
    return Err("Unmatched closing parenthesis")
  }
  let result = if rewrite.edits is Some(edits) {
    if edits.is_empty() {
      return Ok(source)
    }
    let out = StringBuilder()
    let mut previous = 0
    for (start, end, name) in edits {
      out.write_iter(chars[previous:start].iter())
      out.write_string(name)
      previous = end
    }
    out.write_iter(chars[previous:].iter())
    out.to_string()
  } else {
    body
  }
  if result.length() > XmlMaxPieces {
    return Err("Pattern output exceeds the rewrite budget")
  }
  Ok(result)
}

///|
// Use the same spelt-out block name for strict diagnostics and opt-in edits.
// A historical synonym is safe only when the UCD interval is identical.
fn canonical_xml_block(name : String) -> String? {
  let key = unicode_block_key(name[2:])
  guard unicode_blocks.get(key) is Some(encoded) else { return None }
  let mut equivalent = None
  for canonical in xml_unicode_blocks {
    let candidate = unicode_block_key(canonical[:])
    if candidate == key {
      return Some("Is" + canonical)
    }
    if equivalent is None && unicode_blocks.get(candidate) == Some(encoded) {
      equivalent = Some("Is" + canonical)
    }
  }
  equivalent
}

///|
fn write_portable_point(out : StringBuilder, code : Int32) -> Unit {
  let c = code.to_char().unwrap()
  match c {
    '\n' => out.write_string("\\n")
    '\r' => out.write_string("\\r")
    '\t' => out.write_string("\\t")
    '\\' | '[' | ']' | '^' | '-' => {
      out.write_char('\\')
      out.write_char(c)
    }
    _ => out.write_char(c)
  }
}

///|
// Choose the smaller representation. The complement of an empty set is
// every scalar, so even an impossible atom remains valid under quantifiers.
fn write_portable_set(
  out : StringBuilder,
  ranges : Array[(Int32, Int32)],
) -> Unit {
  let base = subtract_ranges(ranges, [(0xD800, 0xDFFF)])
  let inverse = subtract_ranges(unicode_scalar_ranges, base)
  let negate = base.is_empty() ||
    (!inverse.is_empty() && inverse.length() < base.length())
  out.write_string(if negate { "[^" } else { "[" })
  let selected = if negate { inverse } else { base }
  for (lo, hi) in selected {
    write_portable_point(out, lo)
    if hi > lo {
      if hi > lo + 1 {
        out.write_char('-')
      }
      write_portable_point(out, hi)
    }
  }
  out.write_char(']')
}

///|
fn XmlPatternParser::write_set(
  self : XmlPatternParser,
  out : StringBuilder,
  ranges : Array[(Int32, Int32)],
) -> Unit {
  match self.rewrite {
    None => write_regex_set(out, ranges)
    Some(state) if state.edits is None => write_portable_set(out, ranges)
    Some(_) => ()
  }
}

///|
/// Export a whole-value rule for Python readers, including Frictionless 5
/// which adds its own ^ and $. The absolute end is Python syntax, not XSD.
pub fn python_export_pattern(
  source : String,
  normalize_blocks~ : Bool = false,
) -> Result[String, String] {
  let body = match portable_pattern(source, normalize_blocks~) {
    Ok(body) => body
    Err(reason) => return Err(reason)
  }
  let rule = body + "\\Z"
  if rule.length() > XmlMaxPieces {
    return Err("Pattern output exceeds the rewrite budget")
  }
  match PatternMode::Python.compile(rule) {
    Ok(_) => Ok(rule)
    Err(reason) => Err(reason)
  }
}
