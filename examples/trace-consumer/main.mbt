///|
/// Each record has a stable ID. An upstream record was removed, but the
/// downstream jobs still exist. Keep only the first, proven break as direct.
fn main {
  let before = @core.LookupTable::from_csv(
    "old.csv", "id,parent\nsource,\nextract,source\nexport,extract",
  ).unwrap()
  let after = @core.LookupTable::from_csv(
    "new.csv", "id,parent\nextract,source\nexport,extract",
  ).unwrap()
  let trace = @core.trace_csv_dependencies(
    [{ name: "jobs", before, after, keys: ["id"], }],
    [{ parent: "jobs", child: "jobs", references: ["parent"], }],
  ).unwrap()
  for root in trace.roots {
    for item in root.affected {
      println(
        "\{root.root.key[0]} -> \{item.target.key[0]} (\{item.hops}): \{item.kind}",
      )
    }
  }
}
