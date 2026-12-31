///|
/// Regex interpretation is chosen by the caller, never by package metadata.
#derive(Eq, Debug)
pub(all) enum PatternMode {
  Xsd
  Python
}

///|
/// Parsing options. Only the field policy controls dates and CSV repair.
pub struct ValidationPolicy {
  fields : FieldPolicy
  patterns : PatternMode
  priv compare_patterns : Bool
}

///|
/// Use one explicit mode without comparing other dialects.
pub fn FieldPolicy::with_patterns(
  self : FieldPolicy,
  patterns : PatternMode,
) -> ValidationPolicy {
  { fields: self, patterns, compare_patterns: false, }
}

///|
/// The default importer diagnoses disagreement on real values while retaining
/// the XML Schema verdict. Strict and reference imports use only one matcher.
pub fn FieldPolicy::default_validation(self : FieldPolicy) -> ValidationPolicy {
  match self {
    StrictV1 => self.with_patterns(Xsd)
    Reference5 => self.with_patterns(Python)
    Frictionless5 => { fields: self, patterns: Xsd, compare_patterns: true, }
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
/// Match a complete field, including interpreter-only rules. The legacy
/// matcher field is a regular-expression projection: it fails closed for
/// programs that cannot be represented by a regular expression.
pub fn FieldPattern::matches(
  self : FieldPattern,
  value : String,
) -> Result[Bool, String] {
  match self.program {
    Some((program, groups)) => program.matches(value, groups)
    None => Ok(self.matcher.execute(value[:]) is Some(_))
  }
}

///|
fn compile_python_field(source : String) -> Result[FieldPattern, String] {
  match compile_xml_schema_regex(source, legacy_anchors=true) {
    Ok(matcher) => Ok({ source, matcher, comparison: None, program: None, })
    Err(message) => {
      // Never use the interpreter to retry a syntax error or budget failure.
      if message != PythonNeedsProgram {
        return Err(message)
      }
      python_program(source).map(program => {
        source,
        matcher: re"a^",
        comparison: None,
        program: Some(program),
      })
    }
  }
}

///|
// A second expression is diagnostic only. Never retry a failing value under
// a more permissive interpretation. Python-only constructs cannot be XSD.
fn compile_pattern(
  source : String,
  policy : ValidationPolicy,
) -> Result[FieldPattern, String] {
  if policy.patterns is Python {
    return compile_python_field(source)
  }
  match compile_xml_schema_regex(source, legacy_anchors=false) {
    Err(message) => {
      if policy.compare_patterns && compile_python_field(source) is Ok(_) {
        return Err(
          message +
          ". This rule compiles in Python mode. Check its meaning before using --pattern-mode python.",
        )
      }
      Err(message)
    }
    Ok(matcher) => {
      let comparison = if policy.compare_patterns {
        match compile_xml_schema_regex(source, legacy_anchors=true) {
          Ok(other) => Some(other)
          Err(_) => None
        }
      } else {
        None
      }
      Ok({ source, matcher, comparison, program: None, })
    }
  }
}
