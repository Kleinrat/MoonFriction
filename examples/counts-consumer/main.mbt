///|
fn main {
  let header = ["trip_id", "stop_id"]
  let before = @core.GroupCountAccumulator::new("week-1", header, ["trip_id"]).unwrap()
  let after = @core.GroupCountAccumulator::new("week-2", header, ["trip_id"]).unwrap()
  for stop in ["1", "001", "070"] {
    before.feed(["T1", stop]).unwrap()
  }
  for stop in ["1", "070"] {
    after.feed(["T1", stop]).unwrap()
  }
  let report = @core.compare_group_counts(before, after).unwrap()
  for change in report.changes {
    if change.alert {
      println("\{change.key[0]}: \{change.old_count} -> \{change.new_count}")
    }
  }
}
