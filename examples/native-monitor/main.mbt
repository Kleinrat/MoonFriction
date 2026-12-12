///|
fn main {
  let store = @core.DeliveryStore::memory()
  let monitor = @core.DeliveryMonitor::open(store, window=2, min_history=2).unwrap()
  let north : @core.DeliveryChange = Put({
    key: ["001"],
    group: ["north"],
    values: ["tea"],
  })
  let south : @core.DeliveryChange = Put({
    key: ["002"],
    group: ["south"],
    values: ["rice"],
  })
  let timeline = monitor
    .apply_many([
      {
        period: 1,
        revision: 0,
        changes: [north, south, Link(["order"], ["001"])],
      },
      { period: 2, revision: 0, changes: [], },
      { period: 3, revision: 0, changes: [Delete(["001"])], },
    ])
    .unwrap()
  let resumed = @core.DeliveryMonitor::restore(monitor.checkpoint()).unwrap()
  for
    report in resumed
    .apply_many([
      { period: 3, revision: 1, changes: [north], },
      { period: 4, revision: 0, changes: [Delete(["001"])], },
      { period: 4, revision: 1, changes: [north], },
    ])
    .unwrap() {
    timeline.push(report)
  }
  println(@json.to_json(timeline).stringify())
}
