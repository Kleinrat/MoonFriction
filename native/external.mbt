///|
priv struct FindingGroup {
  id : Int32
  mut count : Int64
}

///|
priv struct Findings {
  rules : Array[@core.ExternalRule]
  paths : Array[String]
  limit : Int32
  groups : Map[Int32, FindingGroup]
  invalid : Map[String, Bool]
  journal : Journal
}

///|
fn Findings::add(
  self : Findings,
  id : Int32,
  diagnostic : @core.Diagnostic,
  here : @core.ExternalLocation,
  prior : @core.ExternalLocation?,
) -> Unit {
  let unconditional = id < 0 || self.rules[id].code == "unique"
  if unconditional {
    self.invalid[diagnostic.resource] = true
  }
  let key = if unconditional { -1 } else { id }
  let group = match self.groups.get(key) {
    Some(value) => value
    None => {
      let value : FindingGroup = { id: key, count: 0L, }
      self.groups[key] = value
      value
    }
  }
  group.count += 1L
  if !self.journal.full && group.count > self.limit.to_int64() {
    return
  }
  fn span(loc : @core.ExternalLocation) -> Json {
    {
      "path": self.paths[loc.file],
      "startLine": loc.start_line,
      "endLine": loc.end_line,
    }
  }
  let entry = @json.to_json(diagnostic)
  if entry is Object(fields) {
    fields["source"] = span(here)
    if prior is Some(first) && diagnostic.code == "primary-key-duplicate" {
      fields["firstOccurrence"] = span(first)
    }
  }
  self.journal.record(key, entry)
}

///|
fn Findings::key(
  self : Findings,
  id : Int32,
  here : @core.ExternalLocation,
  prior : @core.ExternalLocation?,
) -> Unit {
  let rule = self.rules[id]
  let message = match rule.code {
    "foreign-key" => "No matching referenced row"
    "unique" => "Duplicate logical value"
    _ => "Duplicate primary key"
  }
  self.add(
    id,
    {
      code: rule.code,
      field: rule.field,
      resource: rule.resource,
      row: here.row,
      message,
    },
    here,
    prior,
  )
}

///|
fn Findings::eligible(self : Findings, id : Int32) -> Bool {
  if id < 0 {
    return true
  }
  let rule = self.rules[id]
  !self.invalid.contains(rule.resource) && !self.invalid.contains(rule.target)
}

///|
async fn Findings::report(
  self : Findings,
  resources : Array[Json],
  stats : Json,
  run : SortedRun,
  jsonl : String?,
) -> Json {
  let mut count = 0L
  for _, group in self.groups {
    if self.eligible(group.id) {
      count += group.count
    }
  }
  let mut errors = []
  match jsonl {
    None => errors = self.replay(run, None, count)
    Some(path) =>
      install_diagnostics(path, file => {
        errors = self.replay(run, Some(file), count)
      })
  }
  {
    "ok": count == 0L,
    "complete": true,
    "error_count": Json::number(count.to_double()),
    "errors": Json::array(errors),
    "resources": Json::array(resources),
    "stats": stats,
  }
}

///|
/// Chunk boundaries cannot split UTF-8 scalars or UTF-16 surrogate pairs.
/// The caller consumes and hashes exactly the prefix decoded here.
fn decoded_chunk(
  bytes : BytesView,
  encoding : String,
  path : String,
  first : Bool,
  last : Bool,
) -> (Int32, String) raise HostError {
  let mut n = bytes.length()
  let error = "Expected " + encoding + " in " + path
  match encoding {
    "utf8" | "utf-8" => {
      if !last {
        n -= 1
        while n > 0 && (bytes[n] & b'\xc0') == b'\x80' {
          n -= 1
        }
      }
      ensure(n > 0, error)
      let text = @utf8.decode(bytes[:n], ignore_bom=first) catch {
        _ => raise Invalid(error)
      }
      (n, text)
    }
    "utf-16" | "utf-16le" | "utf-16be" => {
      let big = encoding == "utf-16be"
      if !last {
        let upper = if big { bytes[n - 2] } else { bytes[n - 1] }
        if upper >= b'\xd8' && upper <= b'\xdb' {
          n -= 2
        }
      }
      ensure(n % 2 == 0, error)
      let text = @utf16.decode(
        bytes[:n],
        ignore_bom=first,
        endianness=if big { Big } else { Little },
      ) catch {
        _ => raise Invalid(error)
      }
      (n, text)
    }
    _ => raise Invalid("Unsupported encoding " + encoding + " in " + path)
  }
}

///|
async fn read_external(
  path : String,
  relative : String,
  encoding : String,
  hash : ResourceDigest,
  sort : PartitionSort,
  session : @api.CsvSession,
  offset : Int32,
) -> (Int64, Json) {
  // Even an empty, headerless part must declare a supported wire encoding.
  ensure(
    ["utf-8", "utf8", "utf-16", "utf-16le", "utf-16be"].contains(encoding),
    "Unsupported encoding " + encoding + " in " + relative,
  )
  let file = @fs.open(path, mode=ReadOnly)
  defer file.close()
  let size = file.size()
  let before = file.mtime()
  let mut position = 0L
  let mut wire = encoding
  while position < size {
    let remaining = size - position
    let take = if remaining > 4096L { 4096 } else { remaining.to_int() }
    let raw = file.peek_exactly(take)
    if position == 0L {
      wire = part_encoding(raw, encoding, relative)
    }
    let (used, text) = decoded_chunk(
      raw,
      wire,
      relative,
      position == 0L,
      remaining <= 4096L,
    )
    hash.add(raw[:used])
    file.drop_exactly(used)
    position += used.to_int64()
    if !@api.push_csv_chunk(session, text) {
      break
    }
    sort.flush()
  }
  let result = @json.parse(@api.finish_csv_stream(session))
  ensure(
    size == file.size() &&
    before.equal(file.mtime()) &&
    before.equal(@fs.mtime(path, follow_symlink=false)),
    "File changed while reading " + relative,
  )
  if json_field(result, "errors") is Some(Array(errors)) {
    for e in errors {
      if e is Object(fields) {
        if fields.get("row") is Some(Number(row, ..)) && row > 0.0 {
          fields["row"] = Json::number(row + offset.to_double())
        }
        if fields.get("source") is Some(Object(span)) {
          span["path"] = Json::string(relative)
        }
      }
    }
  }
  sort.flush()
  (size, result)
}

///|
async fn external_validation(
  bundle : PackageFiles,
  flags : ValidationFlags,
) -> Json {
  let plan = match
    @core.ExternalPlan::new(bundle.tables, policy=flags.policy.fields) {
    Err(errors) => return report_errors(errors, flags)
    Ok(plan) => plan
  }
  let temp = match flags.temp {
    None => @fs.tmpdir(prefix="moonfriction-sort")
    Some(parent) => {
      guard @env.rand(16) is Some(random) else {
        raise Invalid("Cannot allocate temporary name")
      }
      let path = joined(
        @fs.realpath(parent),
        ".mf-sort-" + random.to_array().map(x => x.to_string()).join("-"),
      )
      @fs.mkdir(path, permission=0o700, allow_existing=false)
      path
    }
  }
  defer @fs.remove(temp, recursive=true, allow_missing=true)
  let scanned = []
  let journal : Journal = {
    writer: RunWriter::open(joined(temp, "findings")),
    max_units: flags.budget,
    space: { disk: 0L, peak: 0L, },
    records: 0L,
    full: flags.jsonl is Some(_),
    overflow: false,
  }
  let findings : Findings = {
    rules: plan.rules,
    limit: flags.limit,
    groups: Map([]),
    invalid: Map([]),
    paths: [],
    journal,
  }
  let (stats, run) = {
    defer journal.writer.file.close()
    let sort = PartitionSort::new(temp, flags, journal)
    let paths = findings.paths
    guard json_field(bundle.tables.original, "resources") is Some(Array(items)) &&
      items.length() == bundle.resources.length() else {
      raise Invalid("Invalid resource plan")
    }
    for index, resource in bundle.resources {
      guard resource.location is LocalPaths(parts) else {
        raise Invalid(
          "External validation requires local CSV paths: " + resource.name,
        )
      }
      let dialect = json_field(items[index], "dialect")
        .unwrap_or(Json::empty_object())
        .stringify()
      let digest = ResourceDigest::new(resource)
      let mut rows = 0
      let mut total = 0L
      for name in parts {
        let path = contained(
          bundle.base,
          name,
          bindings=bundle.bindings,
          v1=true,
        )
        let relative = bundle.bindings.get(name).unwrap_or(name)
        let file = paths.length()
        paths.push(relative)
        let session = @api.open_external_part(
          plan,
          index,
          file,
          rows,
          dialect,
          flags.budget / flags.partitions / 4,
          line => sort.add(line),
          (id, e, first, last) => {
            findings.add(
              id,
              e,
              { row: e.row, file, start_line: first, end_line: last, },
              None,
            )
          },
        )
        let (size, result) = read_external(
          path,
          relative,
          resource_encoding(resource),
          digest,
          sort,
          session,
          rows,
        )
        guard json_field(result, "complete") is Some(True) &&
          json_field(result, "rows") is Some(Number(count, ..)) else {
          return @api.with_disk_warnings(result, plan, paths)
        }
        ensure(
          count >= 0.0 && count + rows.to_double() <= 2147483647.0,
          "Too many rows in " + resource.name,
        )
        rows += count.to_int()
        total += size
      }
      digest.finish(resource, total)
      scanned.push(({ "name": resource.name, "rows": rows } : Json))
    }
    let stats = sort.finish(findings)
    (stats, journal.writer.finish())
  }
  let result = findings.report(scanned, stats, run, flags.jsonl)
  @api.with_disk_warnings(result, plan, findings.paths)
}
