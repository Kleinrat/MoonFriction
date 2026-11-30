///|
/// A team and its members reference each other. Reuse the compiled schema plan
/// with a second delivery whose team roster has changed.
fn main {
  let manifest =
    #|{"resources":[
    #|{"name":"teams","path":"teams.csv","schema":{"fields":[{"name":"id"},{"name":"lead"}],
    #|"foreignKeys":[{"fields":"lead","reference":{"resource":"members","fields":"id"}}]}},
    #|{"name":"members","path":"members.csv","schema":{"fields":[{"name":"id"},{"name":"team"}],
    #|"foreignKeys":[{"fields":"team","reference":{"resource":"teams","fields":"id"}}]}}]}
  let plan = @core.ValidationPlan::new(@core.parse_descriptor(manifest).unwrap()).unwrap()
  let teams = @core.validate_table("teams",[@core.field("id",Text),@core.field("lead",Text)],["id","lead"],[["T","M"]]).table
  let members = @core.validate_table("members",[@core.field("id",Text),@core.field("team",Text)],["id","team"],[["M","T"]]).table
  let estimate = plan.estimate({"teams":1,"members":1}).unwrap()
  let first = plan.validate([members,teams])
  println("first batch: \{first.errors.length()} errors, \{estimate.indexes_built} planned indexes")
  let next = plan.validate([teams,{..members, rows:[]}])
  for e in next.errors { println("\{e.resource} row \{e.row}: \{e.field} \{e.code}") }
}
