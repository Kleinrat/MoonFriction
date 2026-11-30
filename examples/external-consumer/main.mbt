///|
/// A host can store each flushed run on disk. This small consumer supplies two
/// independent in-memory readers to illustrate the exact same merge interface.
fn main {
  let manifest =
    #|{"resources":[
    #|  {"name":"stops","path":"stops.csv","schema":{"fields":[{"name":"id","type":"integer"}]}},
    #|  {"name":"visits","path":"visits.csv","schema":{"fields":[{"name":"id","type":"integer"}],
    #|  "foreignKeys":[{"fields":"id","reference":{"resource":"stops","fields":"id"}}]}}]}
  let descriptor = @core.parse_mixed_descriptor(manifest).unwrap()
  let plan = @core.ExternalPlan::new(descriptor).unwrap()
  let runs : Array[Array[String]] = []
  for file, records in [[["01"]], [["1"],["9"]]] {
    let run = @core.ExternalRun::new()
    for i, values in records {
      let loc : @core.ExternalLocation = {row:i+1,file,start_line:i+2,end_line:i+2}
      plan.feed(file,values,[""],loc, line => run.add(line), (_,e) => println(e.message))
    }
    let records = []
    run.flush(line => records.push(line))
    runs.push(records)
  }
  let positions = [0,0]
  let cursor = @core.ExternalKeyCursor::new()
  @core.merge_external_runs(runs.length(), i => {
    let pos = positions[i]
    if pos == runs[i].length() { return "" }
    positions[i] += 1
    runs[i][pos]
  }, line => cursor.feed(line,(id,loc,_) => {
    let rule = plan.rules[id]
    println("\{rule.resource} row \{loc.row}, CSV line \{loc.start_line}: \{rule.code}")
  }))
}
