///|
/// Non-fatal observations for a single validation run. The total counts cells,
/// independently of the error budget. Retain only the first 100 examples.
struct ImportWarnings {
  mut total : Int64
  samples : Array[(Diagnostic, ExternalLocation?)]
}

///|
pub fn ImportWarnings::new() -> ImportWarnings {
  { total: 0L, samples: [], }
}

///|
pub fn ImportWarnings::count(self : ImportWarnings) -> Int64 {
  self.total
}

///|
/// External CSV positions use file indexes. Batch callers can resolve
/// (resource, row) against validate_mixed_package's on_source callback.
pub fn ImportWarnings::examples(
  self : ImportWarnings,
) -> Array[(Diagnostic, ExternalLocation?)] {
  self.samples.copy()
}

///|
/// Invoked only after a successful conversion needing a compatibility rule.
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
      let diagnostic = if field.kind == DateTime {
        issue(
          "datetime-no-zone",
          resource,
          row,
          field.name,
          "Datetime has no timezone. Kept the local clock without assuming UTC. Supply Z or an offset for an absolute instant.",
        )
      } else {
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
  fields.any(f => f.format == LocalIso || f.format == TopoObject)
}
