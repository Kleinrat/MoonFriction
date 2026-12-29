///|
/// Stage complete JSON fragments only. The limit counts UTF-16 code units,
/// not wire bytes. An oversized item goes directly to the writer.
const DiffBatchUnits = 32768

///|
const DiffBatchRows = 128

///|
priv struct DiffOutput {
  write : async (StringView) -> Unit
  buffer : StringBuilder
  mut units : Int32
}

///|
async fn DiffOutput::flush(self : DiffOutput) -> Unit {
  if self.units > 0 {
    (self.write)(self.buffer.to_string())
    self.buffer.reset()
    self.units = 0
  }
}

///|
async fn DiffOutput::append(self : DiffOutput, part : StringView) -> Unit {
  if self.units + part.length() > DiffBatchUnits {
    self.flush()
  }
  if self.units == 0 && part.length() >= DiffBatchUnits / 2 {
    (self.write)(part)
  } else {
    self.buffer.write_view(part)
    self.units += part.length()
  }
}

///|
/// Batch by approximate text size and row count. Repeated column names
/// also contribute to the rendered size, even on very short records.
fn snapshot_units(row : @core.CsvSnapshotRow) -> Int32 {
  let mut units = 64
  for name, value in row.values {
    units += name.length() + value.length() + 6
  }
  units
}

///|
fn change_units(row : @core.CsvChangedRow) -> Int32 {
  let mut units = 96
  for field in row.fields {
    units += field.field.length() +
      field.before.length() +
      field.after.length() +
      36
  }
  for key in row.key {
    units += key.length()
  }
  units
}

///|
/// Strip only the ASCII brackets around a batch. The regular encoder
/// remains responsible for complete elements and their exact wire format.
async fn[T : ToJson] DiffOutput::items(
  self : DiffOutput,
  rows : ArrayView[T],
  estimate : (T) -> Int32,
) -> Unit {
  let mut start = 0
  while start < rows.length() {
    let mut end = start
    let mut units = 0
    while end < rows.length() && end - start < DiffBatchRows {
      let next = estimate(rows[end])
      if end > start && units + next > DiffBatchUnits {
        break
      }
      units += next
      end += 1
    }
    let part = @json.to_json(rows[start:end]).stringify()
    if start > 0 {
      self.append(",")
    }
    self.append(part[1:part.length() - 1])
    start = end
  }
}

///|
async fn[T : ToJson] DiffOutput::array(
  self : DiffOutput,
  rows : Array[T],
  estimate : (T) -> Int32,
) -> Unit {
  self.append("[")
  self.items(rows[:], estimate)
  self.append("]")
}

///|
/// A single duplicated key may have hundreds of thousands of spans.
async fn DiffOutput::conflicts(
  self : DiffOutput,
  rows : Array[@core.CsvKeyConflict],
) -> Unit {
  self.append("[")
  let mut start = 0
  while start < rows.length() {
    if start > 0 {
      self.append(",")
    }
    let mut end = start
    while end < rows.length() &&
          rows[end].old_lines.length() + rows[end].new_lines.length() <=
          DiffBatchRows {
      end += 1
    }
    if end > start {
      self.items(rows[start:end], row => {
        let mut units = 80 +
          24 * (row.old_lines.length() + row.new_lines.length())
        for key in row.key {
          units += key.length()
        }
        units
      })
      start = end
    } else {
      let row = rows[start]
      start += 1
      self.append("{\"key\":")
      self.append(@json.to_json(row.key).stringify())
      self.append(",\"reason\":")
      self.append(Json::string(row.reason).stringify())
      self.append(",\"old_lines\":")
      self.array(row.old_lines, _ => 24)
      self.append(",\"new_lines\":")
      self.array(row.new_lines, _ => 24)
      self.append("}")
    }
  }
  self.append("]")
}

///|
/// Called only after the full comparison succeeds. Derive field order from
/// the normal encoder without creating a second tree for the large lists.
async fn write_diff(
  report : @core.CsvVersionDiff,
  write : async (StringView) -> Unit,
) -> Unit {
  let out : DiffOutput = { write, buffer: StringBuilder(), units: 0, }
  let header : @core.CsvVersionDiff = {
    ..report,
    added: [],
    removed: [],
    changed: [],
    conflicts: [],
  }
  guard! @json.to_json(header) is Object(fields)
  out.append("{\"ok\":\{report.is_clean()},\"complete\":true,\"report\":{")
  let mut first = true
  for name, value in fields {
    if !first {
      out.append(",")
    }
    first = false
    out.append(Json::string(name).stringify())
    out.append(":")
    match name {
      "added" => out.array(report.added, snapshot_units)
      "removed" => out.array(report.removed, snapshot_units)
      "changed" => out.array(report.changed, change_units)
      "conflicts" => out.conflicts(report.conflicts)
      _ => out.append(value.stringify())
    }
  }
  out.append("}}\n")
  out.flush()
}
