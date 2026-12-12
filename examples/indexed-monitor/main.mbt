///|
#derive(@json.FromJson)
priv struct ChangeSet {
  period : Int32
  revision : Int32
  puts : Array[@core.DeliveryRow]
  deletes : Array[Array[String]]
  links : Array[(Array[String], Array[String])]
  unlinks : Array[Array[String]]
}

///|
#derive(@json.FromJson)
priv struct Transaction {
  page : @core.DeliveryProjection
  batch : ChangeSet
}

///|
#cfg(target="native")
#borrow(chunk)
extern "C" fn read_chunk(chunk : FixedArray[Byte]) -> Int32 = "mf_read_chunk"

///|
#cfg(target="native")
fn read_input() -> Bytes {
  let args = @env.args()
  if args.last() != Some("--stdin") {
    return @utf8.encode(args.last().unwrap_or(""))
  }
  let buffer = Buffer()
  let chunk = FixedArray::make(65536, b'\x00')
  for n = read_chunk(chunk); n != 0; n = read_chunk(chunk) {
    if n < 0 {
      abort("Input failed")
    }
    buffer.write_bytesview(Bytes::from_array(chunk[:n])[:])
  }
  buffer.to_bytes()
}

///|
#cfg(not(target="native"))
fn read_input() -> Bytes {
  @utf8.encode(@env.args().last().unwrap_or(""))
}

///|
fn ChangeSet::batch(delta : ChangeSet) -> @core.DeliveryBatch {
  let changes : Array[@core.DeliveryChange] = []
  for row in delta.puts {
    changes.push(Put(row))
  }
  for key in delta.deletes {
    changes.push(Delete(key))
  }
  for pair in delta.links {
    changes.push(Link(pair.0, pair.1))
  }
  for key in delta.unlinks {
    changes.push(Unlink(key))
  }
  { period: delta.period, revision: delta.revision, changes, }
}

///|
/// A reference path using the original in-memory API for recovery measurements.
fn replay(input : String) -> Json {
  let batches : Array[ChangeSet] = @json.from_json(@json.parse(input)) catch {
    _ => return { "error": "Malformed history" }
  }
  let m = @core.DeliveryMonitor::new(window=3, min_history=2).unwrap()
  let mut last : Json = { "error": "Expected a nonempty history" }
  for delta in batches {
    match m.apply(delta.batch()) {
      Ok(r) => last = @json.to_json(r)
      Err(e) => return { "error": e }
    }
  }
  last
}

///|
fn main {
  let input = @utf8.decode(read_input()) catch { _ => "" }
  if input.has_prefix("[") {
    println(replay(input).stringify())
    return
  }
  if !input.has_prefix("{") {
    println("Pass a JSON transaction or use --stdin on Native")
    return
  }
  // Other key orders, optional whitespace and nonstandard shapes use the
  // original decoder. Never relax a failed projection into an empty page.
  // Below one million UTF-16 units the chunk buffers can outweigh
  // temporary JSON storage. Keep those requests on the simpler path.
  let projected = if input.length() > 1048576 &&
    input.has_prefix("{\"batch\":") &&
    input.has_suffix("}}") &&
    !input.has_suffix(",\"sequence\":0}}") {
    Some(parse_projection(input)) catch {
      _ => None
    }
  } else {
    None
  }
  let request : Transaction = match projected {
    Some(value) => value
    None =>
      @json.from_json(@json.parse(input)) catch {
        _ => {
          println(
            ({ "error": "Invalid indexed delivery request" } : Json).stringify(),
          )
          return
        }
      }
  }
  let delta = request.batch
  match
    @core.DeliveryMonitor::stage_index(
      request.page,
      delta.batch(),
      window=3,
      min_history=2,
    ) {
    Ok(patch) => emit_patch(patch)
    Err(e) => println(({ "error": e } : Json).stringify())
  }
}

///|
#cfg(not(target="native"))
fn emit_patch(patch : @core.DeliveryPatch) -> Unit {
  println(@json.to_json(patch).stringify())
}

///|
#cfg(target="native")
#borrow(bytes)
extern "C" fn write_chunk(bytes : Bytes) -> Int32 = "mf_write_chunk"

///|
#cfg(target="native")
fn emit(text : StringView) -> Unit {
  if write_chunk(@utf8.encode(text)) != 1 {
    abort("Output failed")
  }
}

///|
#cfg(target="native")
extern "C" fn finish_output() -> Int32 = "mf_finish_output"

///|
/// Keep the derived envelope. In a wide cascade, avoid constructing
/// a second JSON tree for every child and one huge output string.
/// Locate the four empty slots before writing anything. The structural
/// quotes cannot match user strings because those quotes are escaped.
#cfg(target="native")
fn emit_patch(patch : @core.DeliveryPatch) -> Unit {
  if patch.report.evidence.length() < 256 && patch.originals.length() < 256 {
    println(@json.to_json(patch).stringify())
    return
  }
  let frame = @json.to_json({
    ..patch,
    head: "",
    originals: [],
    seen: [],
    report: { ..patch.report, evidence: [], },
  }).stringify()
  let fields = [
    (",\"head\":\"", fn() { write_head(patch.head) }),
    (",\"originals\":[", fn() { write_items(patch.originals) }),
    (",\"seen\":[", fn() { write_items(patch.seen) }),
    (",\"evidence\":[", fn() { write_items(patch.report.evidence) }),
  ]
  let slices = []
  let mut cursor = 0
  for (marker, _) in fields {
    guard frame[cursor:].find(marker[:]) is Some(pos) else {
      println(@json.to_json(patch).stringify())
      return
    }
    let start = cursor + pos + marker.length()
    slices.push(frame[cursor:start])
    cursor = start
  }
  for i, field in fields {
    emit(slices[i])
    (field.1)()
  }
  emit(frame[cursor:])
  if finish_output() != 1 {
    abort("Output failed")
  }
}

///|
/// The head itself is escaped JSON text. Keep the envelope's quotes and
/// escape one slice at a time, taking care not to split a surrogate pair.
#cfg(target="native")
fn write_head(head : String) -> Unit {
  let mut start = 0
  while start < head.length() {
    let mut end = start + (head.length() - start).min(16384)
    if end < head.length() && head.code_unit_at(end).is_trailing_surrogate() {
      end -= 1
    }
    let quoted = @json.to_json(head[start:end].to_owned()).stringify()
    emit(quoted[1:quoted.length() - 1])
    start = end
  }
}

///|
#cfg(target="native")
fn[T : ToJson] write_items(values : Array[T]) -> Unit {
  let out = StringBuilder()
  for index, value in values {
    if index > 0 {
      out.write_char(',')
    }
    out.write_string(@json.to_json(value).stringify())
    if index % 256 == 255 {
      emit(out.to_string()[:])
      out.reset()
    }
  }
  emit(out.to_string()[:])
}

///|
/// Compact sorted JSON from the SQLite host. Each slice must parse on
/// its own, so a marker inside a nested value cannot truncate an entry.
fn parse_projection(input : String) -> Transaction raise {
  let mut cursor = "{\"batch\":".length()
  fn take(marker : String) -> StringView raise {
    guard input[cursor:].find(marker[:]) is Some(n) else {
      fail("Unrecognized projection")
    }
    let start = cursor
    cursor = start + n + marker.length()
    input[start:start + n]
  }
  let batch : ChangeSet = @json.from_json(
    @json.parse(take(",\"page\":{\"head\":")),
  )
  let head : String = @json.from_json(@json.parse(take(",\"links\":")))
  let links : Array[(Array[String], Array[String])] = read_tuples(
    take(",\"originals\":"),
  )
  let originals : Array[(Array[String], Array[String])] = @json.from_json(
    @json.parse(take(",\"rows\":")),
  )
  let rows : Array[@core.DeliveryRow] = @json.from_json(
    @json.parse(take(",\"seen\":")),
  )
  let seen : Array[(String, Array[String], @core.DeliveryPoint)] = read_tuples(
    take(",\"sequence\":"),
  )
  guard cursor < input.length() - 2 else { fail("Missing sequence") }
  let sequence : Int32 = @json.from_json(
    @json.parse(input[cursor:input.length() - 2]),
  )
  { batch, page: { sequence, head, links, originals, rows, seen, }, }
}

///|
/// Cut only between complete tuples. The library validates each chunk;
/// quoted brackets and escaped quotes cannot create a cut.
fn[T : @json.FromJson] read_tuples(input : StringView) -> Array[T] raise {
  if input.length() < 16384 ||
    !input.has_prefix("[[") ||
    !input.has_suffix("]]") {
    return @json.from_json(@json.parse(input))
  }
  let records = []
  let mut start = 1
  let mut depth = 0
  let mut quoted = false
  let mut i = 1
  while i < input.length() - 1 {
    let c = input.code_unit_at(i)
    if quoted {
      if c == '\\' {
        i += 1
      } else if c == '"' {
        quoted = false
      }
    } else if c == '"' {
      quoted = true
    } else if c == '[' {
      depth += 1
    } else if c == ']' {
      depth -= 1
    } else if c == ',' &&
      depth == 0 &&
      i - start > 16384 &&
      input.code_unit_at(i - 1) == ']' &&
      input.code_unit_at(i + 1) == '[' {
      let group : Array[T] = @json.from_json(
        @json.parse("[" + input[start:i].to_owned() + "]"),
      )
      records.append(group[:])
      start = i + 1
    }
    i += 1
  }
  let group : Array[T] = @json.from_json(
    @json.parse("[" + input[start:].to_owned()),
  )
  records.append(group[:])
  records
}
