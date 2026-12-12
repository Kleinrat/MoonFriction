///|
priv suberror ReconcileError {
  HostFailure(String)
}

///|
priv struct Options {
  master : String
  detail : String
  master_keys : Array[String]
  detail_keys : Array[String]
  limit : Int32
  trim : Bool
}

///|
fn parse_options(args : ArrayView[String]) -> Options raise ReconcileError {
  guard args is ["reconcile", master, detail, .. rest] else {
    raise HostFailure(
      "Usage: moonfriction-native reconcile MASTER.csv DETAIL.csv --key MASTER_COLUMN DETAIL_COLUMN [--max-examples N] [--trim-keys] [--format json]",
    )
  }
  let master_keys = []
  let detail_keys = []
  let mut limit = None
  let mut trim = false
  let mut format = false
  for switches = rest {
    match switches {
      ["--key", master_key, detail_key, .. remaining] => {
        master_keys.push(master_key)
        detail_keys.push(detail_key)
        continue remaining
      }
      ["--trim-keys", .. remaining] if !trim => {
        trim = true
        continue remaining
      }
      ["--max-examples", n, .. remaining] if limit is None &&
        !n.is_empty() &&
        n.iter().all(c => c >= '0' && c <= '9') => {
        limit = Some(
          @string.parse_int(n) catch {
            _ => raise HostFailure("Sample limit is too large")
          },
        )
        continue remaining
      }
      ["--format", "json", .. remaining] if !format => {
        format = true
        continue remaining
      }
      [] => break
      _ =>
        raise HostFailure(
          "Expected --key MASTER_COLUMN DETAIL_COLUMN, --trim-keys, --format json or --max-examples N",
        )
    }
  }
  if master_keys.is_empty() {
    raise HostFailure(
      "Select at least one pair with --key MASTER_COLUMN DETAIL_COLUMN",
    )
  }
  { master, detail, master_keys, detail_keys, limit: limit.unwrap_or(5), trim, }
}

///|
/// Match an incomplete UTF-8 suffix, so a chunk boundary can never remove,
/// corrupt, or duplicate code points. Full chunks still undergo strict decoding.
fn incomplete_suffix(input : BytesView) -> Int32 {
  match input {
    [.., 0xC2..<0xE0] => 1
    [.., 0xE0..<0xF0] => 1
    [.., 0xE0, 0xA0..<0xC0]
    | [.., 0xE1..<0xED, 0x80..<0xC0]
    | [.., 0xED, 0x80..<0xA0]
    | [.., 0xEE..<0xF0, 0x80..<0xC0] => 2
    [.., 0xF0..<=0xF4] => 1
    [.., 0xF0, 0x90..<0xC0]
    | [.., 0xF1..<0xF4, 0x80..<0xC0]
    | [.., 0xF4, 0x80..<0x90] => 2
    [.., 0xF0, 0x90..<0xC0, 0x80..<0xC0]
    | [.., 0xF1..<0xF4, 0x80..<0xC0, 0x80..<0xC0]
    | [.., 0xF4, 0x80..<0x90, 0x80..<0xC0] => 3
    _ => 0
  }
}

///|
async fn read_session(session : @api.CsvSession, path : String) -> String {
  let full = @fs.realpath(path)
  let filename = @path.Path(full).basename().to_owned()
  if @fs.kind(full) != Regular {
    raise HostFailure("Expected a regular file: " + filename)
  }
  if @fs.file_size(full) > 16777216L {
    raise HostFailure(
      "Resource must be a regular file of at most 16 MiB: " + filename,
    )
  }
  let file = @fs.open(full, mode=ReadOnly)
  defer file.close()
  if file.kind() != Regular {
    raise HostFailure("Expected a regular file: " + filename)
  }
  // The core may have already detected an invalid option. The file is still
  // validated above, matching the existing Node host's opening order.
  let mut total = 0
  let mut pending = 0
  // Read exactly the same byte chunk size as the Node host. A valid incomplete
  // UTF-8 suffix remains at the start of the next buffered chunk.
  while @api.push_csv_chunk(session, "") {
    let mut eof = false
    let input = file.peek_exactly(65536 + pending) catch {
      @io.UnexpectedEof => {
        eof = true
        match file.peek() {
          Some(data) => data
          None => break
        }
      }
      error => raise error
    }
    let len = input.length()
    let new_bytes = len - pending
    if total + new_bytes > 16777216 {
      raise HostFailure("CSV exceeds 16 MiB: " + filename)
    }
    let keep = incomplete_suffix(input)
    let used = len - keep
    let text = @utf8.decode(input[:used], ignore_bom=total == pending) catch {
      _ =>
        raise HostFailure("The encoded data was not valid for encoding utf-8")
    }
    total += new_bytes
    pending = keep
    if used > 0 {
      file.drop_exactly(used)
    }
    if !@api.push_csv_chunk(session, text) {
      break
    }
    if eof {
      if pending > 0 {
        raise HostFailure("The encoded data was not valid for encoding utf-8")
      }
      break
    }
  }
  @api.finish_csv_stream(session)
}

///|
fn named(path : String) -> String {
  @path.Path(path).basename().to_owned()
}

///|
fn complete(report : Json) -> Bool {
  report is Object(props) && props.get("complete") is Some(True)
}

///|
fn good(report : Json) -> Bool {
  report is Object(props) && props.get("ok") is Some(True)
}

///|
async fn reconcile(options : Options) -> Json {
  let master = @api.open_reconcile_master(
    named(options.master),
    @json.to_json(options.master_keys).stringify(),
    options.limit,
    options.trim,
  )
  let result = @json.parse(read_session(master, options.master))
  if !complete(result) {
    return result
  }
  let detail = @api.open_reconcile_detail(
    master,
    named(options.detail),
    @json.to_json(options.detail_keys).stringify(),
  )
  @json.parse(read_session(detail, options.detail))
}

///|
async fn main {
  try {
    let result = reconcile(parse_options(@env.args()[1:]))
    @stdio.stdout.text.write(result.stringify(indent=2) + "\n")
    @env.exit(
      if complete(result) {
        if good(result) {
          0
        } else {
          1
        }
      } else {
        2
      },
    )
  } catch {
    error => {
      let message = match error {
        HostFailure(message) => message
        _ => error.to_string()
      }
      let result : Json = { "ok": false, "complete": false, "message": message }
      @stdio.stderr.text.write(result.stringify() + "\n") catch {
        _ => ()
      }
      @env.exit(2)
    }
  }
}
