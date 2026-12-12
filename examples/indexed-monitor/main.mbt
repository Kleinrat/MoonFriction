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
extern "C" fn next_byte() -> Int32 = "getchar"

///|
#cfg(target="native")
fn read_input() -> Bytes {
  let args = @env.args()
  if args.last() != Some("--stdin") {
    return @utf8.encode(args.last().unwrap_or(""))
  }
  let buffer = Buffer()
  for b = next_byte(); b >= 0; b = next_byte() {
    buffer.write_byte(b.to_byte())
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
  let request : Transaction = @json.from_json(@json.parse(input)) catch {
    _ => {
      println(
        ({ "error": "Invalid indexed delivery request" } : Json).stringify(),
      )
      return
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
    Ok(patch) => println(@json.to_json(patch).stringify())
    Err(e) => println(({ "error": e } : Json).stringify())
  }
}
