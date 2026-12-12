///|
/// Use a separate set of keys for each delivery. A stable-width decimal
/// suffix keeps records in the order used by the persisted delivery monitor.
fn sample(n : Int32, today : Bool, reverse : Bool) -> @core.VolumeSample {
  let partitions : Array[@core.ManifestPartition] = []
  let mut total = 0
  for cursor in 0..<n {
    let i = if reverse { n - cursor - 1 } else { cursor }
    if today && i == 0 {
      continue
    }
    let id = (100000000 + i).to_string()
    let count = if today && i == n - 1 { 1 } else { 5 }
    partitions.push({ group: ["north", id], count, })
    total += count
  }
  { total, partitions, }
}

///|
/// A pre-aggregated window can contain counts that would be impractical
/// to expand into CSV rows. Pass a single compact JSON request argument.
#derive(@json.FromJson)
priv struct Window {
  previous : Array[@core.VolumeSample]
  current : @core.VolumeSample
  min_history : Int32
  min_drop : Int32
  mad_multiplier : Int32
}

///|
fn review(request : String) -> Json {
  let w : Window = @json.from_json(@json.parse(request)) catch {
    _ => return { "error": "Malformed window" }
  }
  match
    @core.review_volumes(
      w.previous,
      w.current,
      min_history=w.min_history,
      min_drop=w.min_drop,
      mad_multiplier=w.mad_multiplier,
    ) {
    Ok(result) => @json.to_json(result)
    Err(message) => { "error": message }
  }
}

///|
#cfg(target="js")
fn first_argument() -> Int32 {
  2
}

///|
#cfg(not(target="js"))
fn first_argument() -> Int32 {
  1
}

///|
fn main {
  let args = @env.args()
  let first = first_argument()
  if args.get(first) == Some("--review") {
    println(review(args.get(first + 1).unwrap_or("")).stringify())
    return
  }
  let n = @string.parse_int(args.get(first).unwrap_or("10000")) catch { _ => 0 }
  let periods = @string.parse_int(args.get(first + 1).unwrap_or("8")) catch {
    _ => 0
  }
  let mode = args.get(first + 2).unwrap_or("sorted")
  guard n >= 2 &&
    n <= 1000000 &&
    periods >= 3 &&
    periods <= 64 &&
    (mode == "sorted" || mode == "reverse") else {
    println("Expected 2..1000000 groups, 3..64 periods and sorted or reverse")
    return
  }
  let history = Array::makei(periods, _ => sample(n, false, mode == "reverse"))
  let current = sample(n, true, mode == "reverse")
  let report = @core.review_volumes(history, current).unwrap()
  println(@json.to_json(report).stringify())
}
