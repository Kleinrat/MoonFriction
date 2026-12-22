///|
#derive(@json.FromJson)
priv struct Input {
  name : String
  before : String
  after : String
  keys : Array[String]
}

///|
priv struct Graph {
  tables : Array[Input]
  links : Array[@core.TraceRelationship]
  mappings : Array[@core.LineageMapping]
}

///|
fn parse_graph(value : Json, lineage : Bool) -> Graph raise {
  shape(
    value,
    if lineage {
      ["tables", "relationships", "mappings"]
    } else {
      ["tables", "relationships"]
    },
    "Plan",
  )
  guard value is Object(obj) else { raise Invalid("Expected an object") }
  let table_specs : Array[Json] = @json.from_json(obj["tables"])
  let link_specs : Array[Json] = @json.from_json(obj["relationships"])
  let field_specs : Array[Json] = if lineage {
    @json.from_json(obj["mappings"])
  } else {
    []
  }
  ensure(
    !table_specs.is_empty() &&
    table_specs.length() <= 256 &&
    link_specs.length() <= 1024,
    "Expected 1 to 256 tables and at most 1024 relationships",
  )
  ensure(
    !lineage || (!field_specs.is_empty() && field_specs.length() <= 1024),
    "Expected 1 to 1024 field mappings",
  )
  let widths : Map[String, Int32] = Map([])
  let tables = []
  for item in table_specs {
    shape(item, ["name", "before", "after", "keys"], "Table")
    let table : Input = @json.from_json(item)
    ensure(
      table.name.trim() != "" && !widths.contains(table.name),
      "Blank or duplicate table name: " + table.name,
    )
    require_names(table.keys, table.name)
    ignore(local_parts(table.before, strict=false))
    ignore(local_parts(table.after, strict=false))
    widths[table.name] = table.keys.length()
    tables.push(table)
  }
  let seen = Map([])
  let links = []
  for item in link_specs {
    shape(item, ["parent", "child", "references"], "Relationship")
    let link : @core.TraceRelationship = @json.from_json(item)
    require_names(link.references, "references")
    ensure(
      widths.get(link.parent) == Some(link.references.length()) &&
      widths.contains(link.child),
      "Unknown table or mismatched key arity: " +
      link.parent +
      " -> " +
      link.child,
    )
    let key = @json.to_json(link).stringify()
    ensure(!seen.contains(key), "Duplicate relationship")
    seen[key] = true
    links.push(link)
  }
  let mappings = []
  let unique = Map([])
  for item in field_specs {
    shape(item, ["relationship_index", "source", "target", "mode"], "Mapping")
    let m : @core.LineageMapping = @json.from_json(item)
    ensure(
      m.relationship_index >= 0 &&
      m.relationship_index < links.length() &&
      m.source.trim() != "" &&
      m.target.trim() != "" &&
      (m.mode == "copy" || m.mode == "dependency"),
      "Invalid field mapping",
    )
    let key = (m.relationship_index, m.source, m.target)
    ensure(!unique.contains(key), "Duplicate field mapping")
    unique[key] = true
    mappings.push(m)
  }
  { tables, links, mappings, }
}

///|
/// Preserve the original logical filenames and physical line ranges while
/// avoiding unused values in wide lineage inputs.
async fn graph_report(plan : String, lineage : Bool) -> Json {
  let path = @fs.realpath(plan)
  let root = directory(path)
  let raw = read_json(path)
  let graph = parse_graph(raw, lineage)
  let session = @api.open_csv_trace()
  let budget = Budget::new()
  for table in graph.tables {
    let wanted = table.keys.copy()
    let mut visits = 1
    for link in graph.links {
      if link.child == table.name {
        visits += 1
        for item in link.references {
          wanted.push(item)
        }
      }
    }
    for mapping in graph.mappings {
      let edge = graph.links[mapping.relationship_index]
      if edge.parent == table.name {
        wanted.push(mapping.source)
      }
      if edge.child == table.name {
        wanted.push(mapping.target)
      }
    }
    let projection = if lineage { distinct(wanted) } else { [] }
    for name in [table.before, table.after] {
      let full = contained(root, name)
      @api.add_trace_csv(session, budget.open(full, name, projection~, visits~))
    }
  }
  let response = if lineage {
    @api.lineage_csv_json(session, raw.stringify())
  } else {
    @api.trace_csv_json(session, raw.stringify())
  }
  @json.parse(response)
}
