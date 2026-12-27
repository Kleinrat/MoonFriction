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
/// Hash the bytes already produced or read. A decode/encode round trip
/// would allocate a second copy of each block on every merge pass.
fn run_block_digest(bytes : Bytes) -> String {
  let digest = @sha256.Digest::new()
  for byte in bytes {
    digest.write(byte)
  }
  digest.check_sum()
}

///|
async fn RunWriter::flush(self : RunWriter) -> Unit {
  guard self.units > 0 else { return }
  let bytes = @utf8.encode(self.pending.to_string())
  let header = bytes.length().to_string().pad_start(9, '0') +
    run_block_digest(bytes)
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
    let bytes = self.file.read_exactly(size)
    let text = decode(bytes, self.run.path, strip_bom=false)
    ensure(
      text.has_suffix("\n") && run_block_digest(bytes) == header[9:].to_owned(),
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
/// Each reader keeps a decoded block alive. Trade smaller blocks for
/// fewer merge passes on narrow rows. Wide keys revert to eight readers.
const RunBlockUnits = 16384

///|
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
  mut fan_in : Int32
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
    fan_in: 32,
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
  if line.length() > RunBlockUnits {
    self.fan_in = 8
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
/// Each internal node stores the reader with the least head in its
/// subtree. A missing or exhausted leaf is -1. Equal heads go left,
/// preserving the original reader order without copying any keys.
fn update_winner(
  readers : Array[RunReader],
  tree : FixedArray[Int32],
  node : Int32,
) -> Unit {
  let a = tree[node * 2]
  let b = tree[node * 2 + 1]
  tree[node] = if a < 0 {
    b
  } else if b < 0 || readers[a].head.lexical_compare(readers[b].head) <= 0 {
    a
  } else {
    b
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
  let max_bytes = (RunBlockUnits + self.budget / 2 + 1) * 3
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
    reader.advance(max_bytes)
  }
  if readers.length() > 1 {
    self.merges += 1
  }
  let leaves = readers.length().next_power_of_two()
  let tree = FixedArray::make(2 * leaves, -1)
  for i, reader in readers {
    if !reader.head.is_empty() {
      tree[leaves + i] = i
    }
  }
  for node = leaves - 1; node > 0; node = node - 1 {
    update_winner(readers, tree, node)
  }
  while tree[1] >= 0 {
    let best = tree[1]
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
        if writer.units >= RunBlockUnits {
          writer.flush()
        }
      }
    }
    next.advance(max_bytes)
    let leaf = leaves + best
    if next.head.is_empty() {
      tree[leaf] = -1
    }
    for node = leaf / 2; node > 0; node = node / 2 {
      update_winner(readers, tree, node)
    }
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
      if writer.units >= RunBlockUnits {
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
    // Keep a partial group until the final pass. At 33 runs a 32-way
    // merge only needs one pair written back before the final merge.
    if tier.length() < 2 * self.fan_in - 1 {
      break
    }
    run = self.combine(tier[:self.fan_in].to_owned())
    self.levels[level] = tier[self.fan_in:].to_owned()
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
    }
    // Each full merge removes fan_in - 1 runs. Merge the short group
    // first, always choosing the smallest runs to limit bytes rewritten.
    while active.length() > self.fan_in {
      active.sort_by((a, b) => a.size.compare(b.size))
      let count = 2 + (active.length() - 2) % (self.fan_in - 1)
      let merged = self.combine(active[:count].to_owned())
      active = active[count:].to_owned()
      active.push(merged)
    }
    self.merge(active, None, visit, Some(journal))
    for run in active {
      @fs.remove(run.path)
      self.space.disk -= run.size
    }
  }
}
