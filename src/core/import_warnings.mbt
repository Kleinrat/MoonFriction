///|
/// Non-fatal observations for a single validation run. The total counts cells,
/// independently of the error budget. Retain only the first 100 examples.
struct ImportWarnings {
  csv : CsvRecoveryStats
  mut total : Int64
  samples : Array[(Diagnostic, ExternalLocation?)]
}

///|
pub fn ImportWarnings::new() -> ImportWarnings {
  { total: 0L, samples: [], csv: CsvRecoveryStats::new(), }
}

///|
pub fn ImportWarnings::count(self : ImportWarnings) -> Int64 {
  self.total
}

///|
/// Recovered CSV positions use file indexes. Batch callers can use
/// csv_warning_path for repairs. Other batch warnings resolve
/// (resource, row) against validate_mixed_package's on_source callback.
pub fn ImportWarnings::examples(
  self : ImportWarnings,
) -> Array[(Diagnostic, ExternalLocation?)] {
  self.samples.copy()
}

///|
/// A conversion used an import rule or the two pattern modes disagree.
/// No input text is retained or copied to the diagnostic.
fn ImportWarnings::for_row(
  self : ImportWarnings,
  resource : String,
  row : Int32,
  location? : ExternalLocation,
) -> (Field) -> Unit {
  fn(field) {
    self.total += 1
    if self.samples.length() < 100 {
      let diagnostic = match field.format {
        _ if field.kind is Text =>
          issue(
            "pattern-dialect",
            resource,
            row,
            field.name,
            "XML Schema and Python give opposite results. XML Schema decides this check. Select --pattern-mode xsd or --pattern-mode python to declare the intended rule. To preserve the XML rule for Frictionless, export a copy with --python-patterns.",
          )
        ImportDate =>
          issue(
            "date-unpadded",
            resource,
            row,
            field.name,
            "Normalized a non-canonical year-month-day date. Use zero-padded YYYY-MM-DD for strict validation.",
          )
        ImportAnyDate =>
          issue(
            "date-ambiguous",
            resource,
            row,
            field.name,
            "Both month/day and day/month are valid. Interpreted as month/day/year. Declare a date format to specify the order.",
          )
        _ if field.uses_week_fallback() =>
          issue(
            "date-week-ambiguous",
            resource,
            row,
            field.name,
            "Ambiguous week date. A bare %U/%W resolves to 1900-01-01. In mixed week systems the calendar week wins and a missing calendar year defaults to 1900. Specify an explicit calendar date or use strict validation.",
          )
        LocalIso =>
          issue(
            "datetime-no-zone",
            resource,
            row,
            field.name,
            "Datetime has no timezone. Kept the local clock without assuming UTC. Supply Z or an offset for an absolute instant.",
          )
        _ =>
          issue(
            "topojson-fragment",
            resource,
            row,
            field.name,
            "Standalone TopoJSON geometry. Checked structure only. Supply a complete Topology to verify arc references and connectivity.",
          )
      }
      self.samples.push((diagnostic, location))
    }
  }
}

///|
fn observes_imports(fields : Array[Field]) -> Bool {
  fields.any(f => {
    f.format is (LocalIso | TopoObject | ImportDate | ImportAnyDate) ||
    f.uses_week_fallback() ||
    (f.pattern is Some(p) && p.comparison is Some(_))
  })
}

///|
/// Whether a parsed date or datetime uses the compatibility interpretation
/// of an incomplete or mixed calendar week. A missing value never warns.
pub fn Field::uses_week_fallback(self : Field) -> Bool {
  self.kind is (Date | DateTime) && self.format.has_prefix(ImportWeek)
}
