///|
/// Regex interpretation is chosen by the caller, never by package metadata.
#derive(Eq, Debug)
pub(all) enum PatternMode {
  Xsd
  Python
}

///|
/// Parsing options. CSV repair depends solely on the field policy.
pub struct ValidationPolicy {
  fields : FieldPolicy
  patterns : PatternMode
  priv compare_patterns : Bool
  priv preserve_partial : Bool
}

///|
/// Use one explicit mode without comparing other dialects.
pub fn FieldPolicy::with_patterns(
  self : FieldPolicy,
  patterns : PatternMode,
) -> ValidationPolicy {
  { fields: self, patterns, compare_patterns: false, preserve_partial: false, }
}

///|
/// The default importer diagnoses disagreement on real values while retaining
/// the XML Schema verdict. Strict and reference imports use only one matcher.
pub fn FieldPolicy::default_validation(self : FieldPolicy) -> ValidationPolicy {
  match self {
    StrictV1 => self.with_patterns(Xsd)
    Reference5 => self.with_patterns(Python)
    Frictionless5 => { ..self.with_patterns(Xsd), compare_patterns: true, }
  }
}

///|
/// Compile one field rule. The source is kept verbatim for export.
pub fn PatternMode::compile(
  self : PatternMode,
  source : String,
) -> Result[FieldPattern, String] {
  compile_pattern(source, FieldPolicy::StrictV1.with_patterns(self))
}

///|
#derive(Debug)
priv enum FieldEngine {
  Fast(@string.Regex)
  Counted(CountNode, Bool)
  Ordered(PyNode, Int32)
}

///|
fn FieldEngine::matches(
  self : FieldEngine,
  value : String,
) -> Result[Bool, String] {
  match self {
    Fast(regex) => Ok(regex.execute(value[:]) is Some(_))
    Counted(node, python) => node.matches(value, python)
    Ordered(program, groups) => program.matches(value, groups)
  }
}

///|
/// Match a complete field, including interpreter-only and counted rules.
/// The legacy matcher field fails closed for rules without an NFA projection.
pub fn FieldPattern::matches(
  self : FieldPattern,
  value : String,
) -> Result[Bool, String] {
  self.engine.matches(value)
}

///|
fn field_engine(
  source : String,
  python~ : Bool,
  accept_blocks~ : Bool = false,
) -> Result[FieldEngine, String] {
  let reason = match
    compile_xml_schema_regex(source, legacy_anchors=python, accept_blocks~) {
    Ok(regex) => return Ok(Fast(regex))
    Err(
      "Pattern exceeds the expansion budget"
      | "Pattern repetition exceeds the expansion budget"
      | "Pattern group nesting exceeds 64",
    ) => {
      // Only a backend capacity limit selects this parser. Syntax and
      // anchoring are checked again, in exactly the original dialect.
      if source.length() > XmlMaxPieces {
        return Err("Pattern source exceeds the counter budget")
      }
      let parser : XmlPatternParser = {
        chars: source.to_array(),
        index: 0,
        legacy_anchors: python,
        rewrite: None,
        accept_blocks,
      }
      let result = try {
        let (node, _) = parser.counted()
        return Ok(Counted(node, python))
      } catch {
        InvalidXmlPattern(message) => message
      }
      result
    }
    Err(message) => message
  }
  if python && reason == PythonNeedsProgram {
    python_program(source).map(pair => Ordered(pair.0, pair.1))
  } else {
    Err(reason)
  }
}

///|
// Diagnostic comparisons never influence acceptance. Package metadata
// cannot select a matcher or turn an evaluation error into a pass.
fn compile_pattern(
  source : String,
  policy : ValidationPolicy,
) -> Result[FieldPattern, String] {
  let python = policy.patterns is Python
  let engine = match
    field_engine(source, python~, accept_blocks=policy.compare_patterns) {
    Ok(engine) => engine
    Err(message) => {
      if policy.compare_patterns && field_engine(source, python=true) is Ok(_) {
        return Err(
          message +
          ". This rule compiles in Python mode. Check its meaning before using --pattern-mode python.",
        )
      }
      return Err(message)
    }
  }
  let comparison = if policy.compare_patterns {
    match field_engine(source, python=true) {
      Ok(other) => Some(other)
      Err(_) => None
    }
  } else {
    None
  }
  let matcher = match engine {
    Fast(regex) => regex
    _ => re"a^"
  }
  Ok({ source, matcher, comparison, engine, })
}
