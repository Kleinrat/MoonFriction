///|
fn require_names(names : Array[String], label : String) -> Unit raise HostError {
  let seen = Map([])
  ensure(!names.is_empty(), "Missing columns: " + label)
  for name in names {
    ensure(
      name.trim() != "" && !seen.contains(name),
      "Expected unique nonblank columns: " + label,
    )
    seen[name] = true
  }
}

///|
fn distinct(names : Array[String]) -> Array[String] {
  let seen = Map([])
  for name in names {
    seen[name] = true
  }
  seen.keys().collect()
}

///|
/// Count CSV separators outside quoted text before allocating a table.
/// The core parser still validates the complete record, including omitted fields.
priv struct Budget {
  mut bytes : Int32
  mut fields : Int32
  mut visits : Int32
}

///|
fn Budget::new() -> Budget {
  { bytes: 67108864, fields: 4194304, visits: 1000000, }
}

///|
fn Budget::charge(
  self : Budget,
  data : Bytes,
  width : Int32,
  scans : Int32,
) -> Unit raise HostError {
  let mut rows = 0
  let mut columns = 1
  let mut quoted = false
  let mut last = 0
  fn finish_row() -> Unit {
    self.fields -= columns.min(width)
    columns = 1
    rows += 1
  }
  for i in 0..<data.length() {
    let value = data[i].to_int()
    if value == 34 {
      quoted = !quoted
    } else if !quoted {
      match value {
        44 => {
          columns += 1
          ensure(columns <= 4096, "CSV exceeds the 4096 column limit")
        }
        13 => finish_row()
        10 => if last != 13 { finish_row() }
        _ => ()
      }
    }
    last = value
  }
  if data.length() > 0 && last != 10 && last != 13 {
    finish_row()
  }
  let count = (rows - 1).max(0)
  ensure(self.fields >= 0, "CSV exceeds the 4194304 input cell limit")
  ensure(
    count <= self.visits / scans,
    "CSV exceeds the 1000000 cumulative row-scan limit",
  )
  self.visits -= count * scans
}

///|
async fn Budget::open(
  self : Budget,
  path : String,
  name : String,
  projection~ : Array[String] = [],
  visits~ : Int32 = 1,
) -> @api.LookupCsv {
  let data = read_bytes(path, self.bytes.min(16777216))
  self.bytes -= data.length()
  if projection.is_empty() {
    self.charge(data, 4096, visits)
    @api.open_lookup_csv(name, decode(data, path, strip_bom=false))
  } else {
    self.charge(data, projection.length(), visits)
    @api.open_projected_lookup_csv(
      name,
      decode(data, path),
      FixedArray::from_array(projection),
    )
  }
}

///|
async fn compare_files(args : ArrayView[String], impact : Bool) -> Json {
  let flags = if impact {
    ["--parent-key", "--child-key", "--ref"]
  } else {
    ["--key"]
  }
  let count = if impact { 4 } else { 2 }
  ensure(
    args.length() >= count && (args.length() - count) % 2 == 0,
    command_help(),
  )
  let lists : Map[String, Array[String]] = Map([])
  for f in flags {
    lists[f] = []
  }
  for i = count; i < args.length(); i = i + 2 {
    let option = args[i]
    guard lists.get(option) is Some(list) && !args[i + 1].has_prefix("--") else {
      raise Invalid("Unexpected option or missing value: " + option)
    }
    list.push(args[i + 1])
  }
  let keys = []
  for key in flags {
    require_names(lists[key], key)
    keys.push(@json.to_json(lists[key]).stringify())
  }
  let budget = Budget::new()
  let files = []
  for path in args[:count] {
    ensure(!path.has_prefix("--"), command_help())
    files.push(budget.open(path, @path.Path(path).basename().to_owned()))
  }
  let report = if impact {
    @api.reference_impact_json(
      files[0],
      files[1],
      files[2],
      files[3],
      keys[0],
      keys[1],
      keys[2],
    )
  } else {
    @api.compare_versions_json(files[0], files[1], keys[0])
  }
  @json.parse(report)
}

///|
async fn audit(
  master : String,
  details : String,
  file : String,
  previous~ : (String, String)? = None,
  require_coverage~ : Bool = false,
) -> Json {
  let raw = read_json(file)
  shape(raw, ["keys", "references", "parties", "actor", "totals"], file)
  let rule : @core.EventAuditRule = @json.from_json(raw)
  require_names(rule.keys, "keys")
  require_names(rule.references, "references")
  require_names(rule.parties, "parties")
  if !rule.totals.is_empty() {
    require_names(rule.totals, "totals")
  }
  ensure(
    rule.actor.trim() != "" &&
    rule.keys.length() == rule.references.length() &&
    rule.parties.length() == 2 &&
    (rule.totals.length() == 0 || rule.totals.length() == 2),
    "Invalid event rule",
  )
  let budget = Budget::new()
  let p_fields = distinct(rule.keys + rule.parties + rule.totals)
  let c_fields = distinct(rule.references + [rule.actor])
  let p = budget.open(master, master, projection=p_fields)
  let c = budget.open(details, details, projection=c_fields)
  if previous is Some((pm, pd)) {
    let old_p = budget.open(pm, pm, projection=p_fields)
    let old_c = budget.open(pd, pd, projection=c_fields)
    @json.parse(
      @api.compare_event_audits_json(
        old_p,
        old_c,
        p,
        c,
        raw.stringify(),
        require_coverage,
      ),
    )
  } else {
    @json.parse(@api.audit_event_totals_json(p, c, raw.stringify()))
  }
}
