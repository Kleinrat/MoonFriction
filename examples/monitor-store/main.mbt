///|
/// A small request/reply boundary for a host that owns its database transaction.
/// One invocation stages a series of frames. The host must commit it before returning
/// the report to a caller. See scripts/test_native_monitor.py.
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
priv struct Request {
  frames : Array[String]
  batches : Array[ChangeSet]
}

///|
fn handle(request : Request) -> Result[Json, String] {
  let pending : Array[String] = []
  let store : @core.DeliveryStore = {
    read: () => Ok(request.frames.copy()),
    append: (expected, frame) => {
      if expected != request.frames.length() + pending.length() {
        return Err("stale snapshot")
      }
      pending.push(frame)
      Ok(())
    },
  }
  let monitor = match
    @core.DeliveryMonitor::open(store, window=3, min_history=2) {
    Ok(m) => m
    Err(e) => return Err(e)
  }
  let reports : Array[@core.DeliveryReport] = []
  for delta in request.batches {
    let changes : Array[@core.DeliveryChange] = []
    for row in delta.puts {
      changes.push(Put(row))
    }
    for k in delta.deletes {
      changes.push(Delete(k))
    }
    for pair in delta.links {
      changes.push(Link(pair.0, pair.1))
    }
    for k in delta.unlinks {
      changes.push(Unlink(k))
    }
    match
      monitor.apply({ period: delta.period, revision: delta.revision, changes, }) {
      Ok(report) => reports.push(report)
      Err(e) => return Err(e)
    }
  }
  Ok({
    "expected": request.frames.length(),
    "append": pending,
    "reports": reports,
  })
}

///|
fn main {
  let args = @env.args()
  let input = args[args.length() - 1]
  if !input.has_prefix("{") {
    println("Supply the JSON request as the last argument")
    return
  }
  let req : Request = @json.from_json(@json.parse(input)) catch {
    _ => {
      println("Invalid monitor request")
      return
    }
  }
  match handle(req) {
    Ok(result) => println(result.stringify())
    Err(reason) => println(({ "error": reason } : Json).stringify())
  }
}
