///|
/// Record and field start lines need not coincide. A valid multiline cell
/// earlier in the same record must not inflate the number of lines at risk.
priv struct CsvRepair {
  kind : String
  first : Int32
  last : Int32
  field : Int32
  prior_records : Int32
  extra_lines : Int32
}

///|
priv struct CsvRecovery {
  notify : (CsvRepair) -> Unit
  finish : (Int32, Int32) -> Unit
  literal_suffix_quotes : Bool
  mut records : Int32
  mut field_line : Int32
}

///|
/// Totals are independent of the bounded warning sample. Count only CSV
/// parts with repairs, and only count their lines and rows after EOF.
priv struct CsvRecoveryStats {
  paths : Map[(String, Int32), String]
  mut repairs : Int64
  mut parts : Int32
  mut finished : Int32
  mut lines : Int64
  mut rows : Int64
  mut possible_absorbed : Int64
}

///|
fn CsvRecoveryStats::new() -> CsvRecoveryStats {
  {
    paths: Map([]),
    repairs: 0L,
    parts: 0,
    finished: 0,
    lines: 0L,
    rows: 0L,
    possible_absorbed: 0L,
  }
}

///|
/// Returns a summary only when quote recovery was used. Physical lines
/// are not a count of logical records before recovery.
pub fn ImportWarnings::csv_recovery(self : ImportWarnings) -> Json? {
  let s = self.csv
  guard s.repairs > 0L else { return None }
  let result : Json = {
    "repairCount": Json::number(s.repairs.to_double()),
    "affectedParts": s.parts,
    "complete": s.finished == s.parts,
    "inputPhysicalLines": Json::number(s.lines.to_double()),
    "outputDataRows": Json::number(s.rows.to_double()),
    "possibleAbsorbedLines": Json::number(s.possible_absorbed.to_double()),
    "possibleRowLoss": s.possible_absorbed > 0L,
  }
  if s.possible_absorbed > 0L && result is Object(fields) {
    fields["warning"] = "A damaged field spans physical lines. It may have absorbed other records. Verify the original rows before use."
  }
  Some(result)
}

///|
/// Batch CSV warnings retain the exact path even for repeated headers
/// (all row zero). External readers instead use their host's file table.
pub fn ImportWarnings::csv_warning_path(
  self : ImportWarnings,
  resource : String,
  file : Int32,
) -> String? {
  self.csv.paths.get((resource, file))
}

///|
fn reference_csv_reader(
  settings : TabularCsvSettings,
  name : String,
  names : Array[String],
  file : Int32,
  offset : Int32,
  warnings : ImportWarnings?,
  path? : String,
) -> CsvRecordReader {
  let mut affected = false
  fn notify(repair : CsvRepair) -> Unit {
    guard warnings is Some(log) else { return }
    let stats = log.csv
    if !affected {
      affected = true
      stats.parts += 1
    }
    stats.repairs += 1L
    stats.possible_absorbed += repair.extra_lines.to_int64()
    log.total += 1L
    guard log.samples.length() < 100 else { return }
    let part_row = if settings.header {
      repair.prior_records
    } else {
      repair.prior_records + 1
    }
    let row = if part_row == 0 { 0 } else { offset + part_row }
    let position : ExternalLocation = {
      row,
      file,
      start_line: repair.first,
      end_line: repair.last,
    }
    if path is Some(p) {
      stats.paths[(name, file)] = p
    }
    let field = names.get(repair.field - 1).unwrap_or("")
    let impact = if repair.extra_lines > 0 {
      " The field includes \{repair.extra_lines} additional physical line(s) and may have absorbed other records. Check the original rows."
    } else {
      " Review the recovered value."
    }
    let finding = if repair.kind == "unclosed-quote" {
      issue(
        "csv-unclosed-quote",
        name,
        row,
        field,
        "Unclosed quoted field. Read through the end of this CSV part, including any final line break." +
        impact,
      )
    } else {
      issue(
        "csv-trailing-text",
        name,
        row,
        field,
        "Kept text following a closing quote in the same field." + impact,
      )
    }
    log.samples.push((finding, Some(position)))
  }
  fn finish(lines : Int32, records : Int32) -> Unit {
    if affected && warnings is Some(log) {
      let stats = log.csv
      stats.finished += 1
      stats.lines += lines.to_int64()
      let rows = if settings.header { records - 1 } else { records }
      stats.rows += rows.to_int64()
    }
  }
  CsvRecordReader::make(
    settings,
    Some({
      notify,
      finish,
      literal_suffix_quotes: true,
      records: 0,
      field_line: 1,
    }),
  )
}

///|
/// Open a CSV part for an external plan. Regular plans retain strict
/// framing even when this constructor is called explicitly.
pub fn ExternalPlan::reference_reader(
  self : ExternalPlan,
  index : Int32,
  file : Int32,
  offset : Int32,
  settings : TabularCsvSettings,
) -> CsvRecordReader {
  guard self.reference_quotes && self.resources.get(index) is Some(resource) else {
    return CsvRecordReader::new(settings)
  }
  reference_csv_reader(
    settings,
    resource.name,
    resource.fields.map(f => f.name),
    file,
    offset,
    Some(self.warnings),
  )
}
