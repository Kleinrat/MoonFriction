///|
fn check_revision() -> Json raise {
  let monitor = value(@core.DeliveryMonitor::new(window=2, min_history=2))
  let tea : @core.DeliveryChange = Put({
    key: ["north", "001"],
    group: ["north"],
    values: ["tea"],
  })
  let remove : @core.DeliveryChange = Delete(["north", "001"])
  let changes : Array[Array[@core.DeliveryChange]] = [
    [
      Put({ key: ["north", "1"], group: ["north"], values: ["rice"], }),
      tea,
      Link(["101"], ["north", "1"]),
      Link(["102"], ["north", "001"]),
    ],
    [],
    [remove],
    [],
    [tea],
    [remove],
    [tea],
    [],
    [],
  ]
  let batches : Array[@core.DeliveryBatch] = Array::makei(changes.length(), i => {
    period: i + 1,
    revision: 0,
    changes: changes[i],
  })
  value(monitor.apply_many(batches[:3].to_owned())) |> ignore
  let anchor = monitor.anchor()
  let suffix = value(monitor.apply_many(batches[3:].to_owned()))
  let original = monitor.checkpoint()
  let correction : @core.DeliveryBatch = {
    period: 3,
    revision: 1,
    changes: [tea],
  }
  let mut polls = 0
  let stopped = monitor.revise(correction, anchor~, cancelled=() => {
    polls += 1
    polls >= 4
  })
  guard stopped is Err(_) && polls >= 4 && monitor.checkpoint() == original else {
    fail("cancelling the replay must leave the original journal intact")
  }
  let branch = value(monitor.revise(correction, anchor~))
  let receipt = branch.receipt
  value(monitor.verify_revision(branch.monitor, correction, receipt))
  let changed = { ..receipt, replayed: receipt.replayed - 1, }
  guard monitor.verify_revision(branch.monitor, correction, changed) is Err(_) else {
    fail("accepted a receipt that omits the last replayed batch")
  }
  let states = branch.reports.map(r => r.status)
  guard receipt.reused == 3 &&
    receipt.restored == 0 &&
    receipt.replayed == 6 &&
    states ==
    [
      "recovered", "normal", "normal", "recurring", "recovered", "normal", "normal",
    ] &&
    branch.reports[1].baseline is [_, { period: 3, revision: 1, }] &&
    suffix[0].open_count > 0 &&
    branch.reports[1].open_count == 0 else {
    fail("unexpected replay range, baseline or alert transitions")
  }
  // Use a fresh monitor and ordinary chronological writes as a second path.
  let fresh = value(@core.DeliveryMonitor::new(window=2, min_history=2))
  value(fresh.apply_many(batches[:3].to_owned())) |> ignore
  let expected = value(fresh.apply_many([correction, ..batches[3:]]))
  let resumed = value(
    @core.DeliveryMonitor::restore(branch.monitor.checkpoint()),
  )
  let next : @core.DeliveryBatch = {
    period: 10,
    revision: 0,
    changes: [remove],
  }
  let original_next = value(fresh.apply(next))
  let restored_next = value(resumed.apply(next))
  guard @json.to_json(expected) == @json.to_json(branch.reports) &&
    fresh.checkpoint() == resumed.checkpoint() &&
    @json.to_json(original_next) == @json.to_json(restored_next) &&
    monitor.checkpoint() == original else {
    fail("revised history disagrees with a chronological rebuild")
  }
  {
    "receipt": @json.to_json(receipt),
    "states": @json.to_json(states),
    "continued": restored_next.period,
  }
}
