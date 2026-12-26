///|
/// An error on the final row of a table can invalidate key checks from
/// earlier parts and other tables. Record provisional findings on disk, then
/// stream only eligible findings after the last uniqueness check. The sample
/// cap applies per group during collection, globally at replay. All findings
/// are journaled when the caller asks for a complete JSON Lines file.
priv struct Journal {
  writer : RunWriter
  space : RunSpace
  max_units : Int32
  full : Bool
  mut overflow : Bool
  mut records : Int64
}

///|
fn Journal::record(self : Journal, id : Int32, entry : Json) -> Unit {
  if self.overflow {
    return
  }
  let line = id.to_string() + "\t" + entry.stringify()
  if line.length() + 1 > self.max_units - self.writer.units {
    self.overflow = true
    return
  }
  self.writer.append(line)
  self.records += 1L
}

///|
fn Journal::ready(self : Journal) -> Bool {
  self.writer.units >= 32768 || self.overflow
}

///|
async fn Journal::drain(self : Journal) -> Unit {
  ensure(
    !self.overflow,
    "Diagnostic burst exceeds the buffer. Increase --memory-mib",
  )
  let old = self.writer.size
  self.writer.flush()
  self.space.disk += self.writer.size - old
  self.space.peak = self.space.peak.max(self.space.disk)
}

///|
/// Digest the intended output as it is produced. A write offset can survive
/// a partial truncation, so a final length check alone cannot detect holes.
priv struct DiagnosticSink {
  file : @fs.File
  digest : @sha256.Digest
}

///|
async fn DiagnosticSink::write(self : DiagnosticSink, data : Bytes) -> Unit {
  self.file.write(data)
  for byte in data {
    self.digest.write(byte)
  }
}

///|
async fn install_diagnostics(
  target : String,
  write : async (DiagnosticSink) -> Unit,
) -> Unit {
  let name = @path.Path(target).basename().to_owned()
  ensure(
    component_ok(name) && !target.has_suffix("/") && !target.has_suffix("\\"),
    "Expected a filename for --errors-jsonl",
  )
  let folder = @fs.realpath(directory(target))
  guard @env.rand(16) is Some(random) else {
    raise Invalid("Cannot allocate temporary name")
  }
  let tmp = joined(
    folder,
    ".mf-diagnostics-" + random.to_array().map(x => x.to_string()).join("-"),
  )
  @fs.mkdir(tmp, permission=0o700, allow_existing=false)
  defer @fs.remove(tmp, recursive=true, allow_missing=true)
  let file = joined(tmp, "complete.jsonl")
  let digest = @sha256.Digest::new()
  {
    let out = @fs.open(
      file,
      mode=WriteOnly,
      create_mode=CreateNew,
      permission=0o600,
      sync=NoSync,
    )
    defer out.close()
    write({ file: out, digest, })
    out.sync()
  }
  let delivery = Delivery::open(tmp)
  let checksum = delivery.hash("complete.jsonl")
  delivery.finish()
  ensure(
    checksum == digest.check_sum(),
    "Incomplete or changed JSON Lines file",
  )
  @fs.rename(file, joined(folder, name), replace=false)
}

///|
async fn Findings::replay(
  self : Findings,
  run : SortedRun,
  target : DiagnosticSink?,
  expected : Int64,
) -> Array[Json] {
  let file = @fs.open(run.path, mode=ReadOnly)
  defer file.close()
  let reader : RunReader = {
    run,
    file,
    position: 0L,
    seal: "",
    buffer: "",
    head: "",
  }
  let errors = []
  let pending = StringBuilder()
  let mut seen = 0L
  let mut eligible = 0L
  let mut units = 0
  let mut output_bytes = 0L
  while true {
    reader.advance(self.journal.max_units * 3)
    let line = reader.head
    if line.is_empty() {
      break
    }
    guard line.find_code_unit('\t') is Some(tab) else {
      raise Invalid("Malformed diagnostic journal")
    }
    let id = @string.parse_int(line[:tab].to_owned()) catch {
      _ => raise Invalid("Invalid diagnostic group")
    }
    ensure(self.groups.contains(id), "Unknown diagnostic group")
    seen += 1L
    if !self.eligible(id) {
      continue
    }
    eligible += 1L
    let message = line[tab + 1:]
    if errors.length() < self.limit {
      errors.push(@json.parse(message.to_owned()))
    }
    if target is Some(out) {
      pending.write_view(message)
      pending.write_char('\n')
      units += message.length() + 1
      if units >= 32768 {
        let bytes = @utf8.encode(pending.to_string())
        out.write(bytes)
        output_bytes += bytes.length().to_int64()
        pending.reset(keep_capacity=true)
        units = 0
      }
    }
  }
  ensure(
    seen == self.journal.records &&
    errors.length().to_int64() == expected.min(self.limit.to_int64()),
    "Incomplete diagnostic sample",
  )
  if target is Some(out) {
    let tail = @utf8.encode(pending.to_string())
    if tail.length() > 0 {
      out.write(tail)
    }
    ensure(
      eligible == expected &&
      out.file.size() == output_bytes + tail.length().to_int64(),
      "Incomplete JSON Lines file",
    )
  }
  errors
}
