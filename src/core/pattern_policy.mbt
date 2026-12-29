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
/// Compile once per schema. A second expression is diagnostic only. Never
/// retry a failing value under a more permissive interpretation.
fn compile_pattern(
  source : String,
  policy : ValidationPolicy,
) -> Result[FieldPattern, String] {
  let main = compile_xml_schema_regex(
    source,
    legacy_anchors=policy.patterns is Python,
  )
  if !policy.compare_patterns {
    return main.map(matcher => { source, matcher, comparison: None, })
  }
  match main {
    Err(message) =>
      match compile_xml_schema_regex(source, legacy_anchors=true) {
        Ok(_) =>
          Err(
            message +
            ". This rule compiles in Python mode. Check its meaning before using --pattern-mode python.",
          )
        Err(_) => Err(message)
      }
    Ok(matcher) => {
      let comparison = match
        compile_xml_schema_regex(source, legacy_anchors=true) {
        Ok(other) => Some(other)
        Err(_) => None
      }
      Ok({ source, matcher, comparison, })
    }
  }
}
