///|
/// A run is a sequence of framed blocks. Keep one digest and one byte count
/// per run, not a list of offsets proportional to the number of rows.
priv struct SortedRun {
  path : String
  size : Int64
  seal : String
}

///|
priv struct RunWriter {
  path : String
  file : @fs.File
  pending : StringBuilder
  mut units : Int32
  mut seal : String
  mut size : Int64
}

///|
async fn RunWriter::open(path : String) -> RunWriter {
  let file = @fs.open(
    path,
    mode=WriteOnly,
    create_mode=CreateNew,
    sync=NoSync,
    permission=0o600,
  )
  {
    file,
    path,
    pending: StringBuilder(capacity=33792),
    units: 0,
    seal: "",
    size: 0L,
  }
}

///|
fn RunWriter::append(self : RunWriter, line : String) -> Unit {
  self.pending.write_string(line)
  self.pending.write_char('\n')
  self.units += line.length() + 1
}

///|
async fn RunWriter::flush(self : RunWriter) -> Unit {
  guard self.units > 0 else { return }
  let raw = self.pending.to_string()
  let bytes = @utf8.encode(raw)
  let header = bytes.length().to_string().pad_start(9, '0') + sha(raw)
  self.seal = sha(self.seal + header)
  self.file.write(@utf8.encode(header))
  self.file.write(bytes)
  self.size += 73L + bytes.length().to_int64()
  self.pending.reset(keep_capacity=true)
  self.units = 0
}

///|
async fn RunWriter::finish(self : RunWriter) -> SortedRun {
  self.flush()
  ensure(self.size == self.file.size(), "Short write to external run")
  { path: self.path, size: self.size, seal: self.seal, }
}

///|
priv struct RunReader {
  run : SortedRun
  file : @fs.File
  mut position : Int64
  mut seal : String
  mut buffer : StringView
  mut head : StringView
}

///|
/// Never pass a partial or damaged block into the typed projection cursor.
async fn RunReader::advance(self : RunReader, max_bytes : Int32) -> Unit {
  if self.buffer.is_empty() {
    if self.position == self.run.size {
      ensure(
        self.seal == self.run.seal && self.file.size() == self.position,
        "External run changed or was truncated",
      )
      self.head = ""
      return
    }
    let header = decode(
      self.file.read_exactly(73),
      self.run.path,
      strip_bom=false,
    )
    let message = "Invalid external run frame"
    ensure(
      header.length() == 73 && header[:9].iter().all(c => c >= '0' && c <= '9'),
      message,
    )
    let size = @string.parse_int(header[:9].to_owned()) catch {
      _ => raise Invalid(message)
    }
    ensure(
      size > 0 &&
      size <= max_bytes &&
      self.position + 73L + size.to_int64() <= self.run.size,
      message,
    )
    let text = decode(
      self.file.read_exactly(size),
      self.run.path,
      strip_bom=false,
    )
    ensure(
      text.has_suffix("\n") && sha(text) == header[9:].to_owned(),
      "Corrupt external run block",
    )
    self.seal = sha(self.seal + header)
    self.position += 73L + size.to_int64()
    self.buffer = text[:]
  }
  guard self.buffer.find_code_unit('\n') is Some(end) && end > 0 else {
    raise Invalid("Invalid external run record")
  }
  self.head = self.buffer[:end]
  self.buffer = self.buffer[end + 1:]
}

///|
/// Merge eight inputs at a time. Heads are views into the current blocks.
/// Only the last pass converts individual keys to strings for the cursor.
priv struct NativeSort {
  root : String
  budget : Int32
  levels : Array[Array[SortedRun]]
  lines : Array[String]
  mut charged : Int32
  mut overflow : Bool
  mut serial : Int32
  mut runs : Int32
  mut merges : Int32
  space : RunSpace
  bucket : Int32
}

///|
fn NativeSort::new(
  root : String,
  budget : Int32,
  space : RunSpace,
  bucket : Int32,
) -> NativeSort {
  {
    root,
    budget,
    levels: [],
    lines: [],
    charged: 0,
    overflow: false,
    serial: 0,
    runs: 0,
    merges: 0,
    space,
    bucket,
  }
}

///|
/// The CSV callbacks are synchronous. Drain between small input chunks.
/// Reject pathological projection fan-out rather than buffering indefinitely.
fn NativeSort::add(self : NativeSort, line : String) -> Unit {
  guard !self.overflow else { return }
  if line.length() > (self.budget - 64) / 2 {
    self.overflow = true
    return
  }
  let cost = 64 + 2 * line.length()
  if self.charged + cost > self.budget * 2 {
    self.overflow = true
    return
  }
  self.charged += cost
  self.lines.push(line)
}

///|
async fn NativeSort::writer(self : NativeSort) -> RunWriter {
  self.serial += 1
  RunWriter::open(
    joined(self.root, self.bucket.to_string() + "-" + self.serial.to_string()),
  )
}

///|
fn NativeSort::account(self : NativeSort, run : SortedRun) -> Unit {
  self.space.disk += run.size
  if self.space.disk > self.space.peak {
    self.space.peak = self.space.disk
  }
}

///|
async fn NativeSort::merge(
  self : NativeSort,
  runs : Array[SortedRun],
  output : RunWriter?,
  visit : (String) -> Unit,
  journal : Journal?,
) -> Unit {
  let readers : Array[RunReader] = []
  defer readers.each(reader => reader.file.close())
  for run in runs {
    let file = @fs.open(run.path, mode=ReadOnly)
    let reader : RunReader = {
      run,
      file,
      position: 0L,
      seal: "",
      buffer: "",
      head: "",
    }
    readers.push(reader)
    reader.advance((32768 + self.budget / 2 + 1) * 3)
  }
  if readers.length() > 1 {
    self.merges += 1
  }
  while true {
    let mut best = -1
    for i, reader in readers {
      if !reader.head.is_empty() &&
        (best == -1 || reader.head.lexical_compare(readers[best].head) < 0) {
        best = i
      }
    }
    guard best >= 0 else { break }
    let next = readers[best]
    match output {
      None => {
        visit(next.head.to_owned())
        if journal is Some(j) && j.ready() {
          j.drain()
        }
      }
      Some(writer) => {
        writer.pending.write_view(next.head)
        writer.pending.write_char('\n')
        writer.units += next.head.length() + 1
        if writer.units >= 32768 {
          writer.flush()
        }
      }
    }
    next.advance((32768 + self.budget / 2 + 1) * 3)
  }
}

///|
async fn NativeSort::combine(
  self : NativeSort,
  inputs : Array[SortedRun],
) -> SortedRun {
  let writer = self.writer()
  defer writer.file.close()
  self.merge(inputs, Some(writer), _ => (), None)
  let run = writer.finish()
  self.account(run)
  for old in inputs {
    @fs.remove(old.path)
    self.space.disk -= old.size
  }
  run
}

///|
async fn NativeSort::flush(self : NativeSort, force~ : Bool = false) -> Unit {
  ensure(
    !self.overflow,
    "Projected key or input fan-out exceeds the sort buffer. Increase --memory-mib",
  )
  guard self.charged > 0 && (force || self.charged >= self.budget) else {
    return
  }
  self.lines.sort_by((a, b) => a.lexical_compare(b))
  let mut run = {
    let writer = self.writer()
    defer writer.file.close()
    for line in self.lines {
      writer.append(line)
      if writer.units >= 32768 {
        writer.flush()
      }
    }
    writer.finish()
  }
  self.account(run)
  self.lines.clear()
  self.charged = 0
  self.runs += 1
  let mut level = 0
  while true {
    if self.levels.length() <= level {
      self.levels.push([])
    }
    let tier = self.levels[level]
    tier.push(run)
    if tier.length() < 8 {
      break
    }
    run = self.combine(tier)
    tier.clear()
    level += 1
  }
}

///|
async fn NativeSort::finish(
  self : NativeSort,
  visit : (String) -> Unit,
  journal : Journal,
) -> Unit {
  ensure(
    !self.overflow,
    "Projected key or input fan-out exceeds the sort buffer",
  )
  if self.runs == 0 {
    self.lines.sort_by((a, b) => a.lexical_compare(b))
    for line in self.lines {
      visit(line)
      if journal.ready() {
        journal.drain()
      }
    }
    self.lines.clear()
  } else {
    self.flush(force=true)
    let mut active = []
    for tier in self.levels {
      active.append(tier)
      while active.length() > 8 {
        let merged = self.combine(active[:8].to_owned())
        active = active[8:].to_owned()
        active.insert(0, merged)
      }
    }
    self.merge(active, None, visit, Some(journal))
    for run in active {
      @fs.remove(run.path)
      self.space.disk -= run.size
    }
  }
}
