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
/// Charge a full CSV before parsing it, with identical limits in both paths.
fn Budget::full_csv(
  self : Budget,
  data : Bytes,
  path : String,
  visits : Int32,
) -> String raise HostError {
  self.bytes -= data.length()
  self.charge(data, 4096, visits)
  decode(data, path, strip_bom=false)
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
  if projection.is_empty() {
    @api.open_lookup_csv(name, self.full_csv(data, path, visits))
  } else {
    self.bytes -= data.length()
    self.charge(data, projection.length(), visits)
    @api.open_projected_lookup_csv(
      name,
      decode(data, path),
      FixedArray::from_array(projection),
    )
  }
}

///|
/// Preserve host I/O and budget error precedence over invalid CSV syntax.
async fn read_diff_table(
  budget : Budget,
  path : String,
) -> Result[@core.LookupTable, String] {
  ensure(!path.has_prefix("--"), command_help())
  let data = read_bytes(path, budget.bytes.min(16777216))
  @core.LookupTable::from_csv(
    @path.Path(path).basename().to_owned(),
    budget.full_csv(data, path, 1),
  )
}

///|
/// Validate flags before opening either input. File and budget errors on
/// the right must still take precedence over a deferred CSV parse error.
fn comparison_columns(
  args : ArrayView[String],
  count : Int32,
  flags : Array[String],
) -> Map[String, Array[String]] raise HostError {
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
  for key in flags {
    require_names(lists[key], key)
  }
  lists
}

///|
async fn compare_versions(args : ArrayView[String]) -> @core.CsvVersionDiff {
  let keys = comparison_columns(args, 2, ["--key"])["--key"]
  let budget = Budget::new()
  let before = read_diff_table(budget, args[0])
  let after = read_diff_table(budget, args[1])
  let old = match before {
    Ok(t) => t
    Err(e) => raise Invalid(e)
  }
  let current = match after {
    Ok(t) => t
    Err(e) => raise Invalid(e)
  }
  match @core.compare_csv_versions(old, current, keys) {
    Err(message) => raise Invalid(message)
    Ok(report) => report
  }
}

///|
async fn compare_impact(args : ArrayView[String]) -> Json {
  let flags = ["--parent-key", "--child-key", "--ref"]
  let count = 4
  let lists = comparison_columns(args, count, flags)
  let budget = Budget::new()
  let keys = flags.map(key => @json.to_json(lists[key]).stringify())
  let files = []
  for path in args[:count] {
    ensure(!path.has_prefix("--"), command_help())
    files.push(budget.open(path, @path.Path(path).basename().to_owned()))
  }
  let report = @api.reference_impact_json(
    files[0],
    files[1],
    files[2],
    files[3],
    keys[0],
    keys[1],
    keys[2],
  )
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
