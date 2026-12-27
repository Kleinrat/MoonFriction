///|
test "revision: delivery three corrected after nine, all reports match a fresh replay" {
  let store = DeliveryStore::memory()
  let m = DeliveryMonitor::open(store, window=2, min_history=2).unwrap()
  let a = delivery_put("001")
  let batches = [
    delivery_batch(1, [a, Link(["order"], ["001"])]),
    delivery_batch(2, []),
    delivery_batch(3, [Delete(["001"])]),
    delivery_batch(4, []),
    delivery_batch(5, [a]),
    delivery_batch(6, [Delete(["001"])]),
    delivery_batch(7, [a]),
    delivery_batch(8, []),
    delivery_batch(9, []),
  ]
  let original = m.apply_many(batches[:3].to_owned()).unwrap()
  let pin = m.anchor()
  for r in m.apply_many(batches[3:].to_owned()).unwrap() {
    original.push(r)
  }
  let saved = m.checkpoint()
  let correction = delivery_batch(3, [a], revision=1)
  let result = m.revise(correction, anchor=pin).unwrap()
  let receipt = result.receipt
  assert_eq(receipt.parent_length, 9)
  assert_eq(receipt.reused, 3)
  assert_eq(receipt.restored, 0)
  assert_eq(receipt.replayed, 6)
  assert_eq(receipt.prior.period, 3)
  assert_eq(receipt.prior.revision, 0)
  assert_eq(receipt.correction.revision, 1)
  let fresh = DeliveryMonitor::new(window=2, min_history=2).unwrap()
  let ordered = batches.copy()
  ordered.insert(3, correction)
  let all = fresh.apply_many(ordered).unwrap()
  let r = result.reports
  assert_eq(@json.to_json(r), @json.to_json(all[3:].to_owned()))
  assert_eq(
    @json.to_json(original[:3].to_owned()),
    @json.to_json(all[:3].to_owned()),
  )
  assert_eq(result.monitor.checkpoint(), fresh.checkpoint())
  assert_eq(r.map(v => v.status), [
    "recovered", "normal", "normal", "recurring", "recovered", "normal", "normal",
  ])
  assert_eq(original[3].status, "alert")
  assert_eq(original[3].baseline.map(p => p.period), [1, 2])
  assert_eq(r[1].baseline.map(p => p.period), [2, 3])
  assert_eq(r[1].baseline[1].revision, 1)
  assert_eq(r[0].evidence[0].kind, "broken_reference")
  assert_eq(r[0].evidence[0].transition, "resolved")
  assert_eq(r[3].evidence[0].transition, "recurring")
  assert_eq(r[3].evidence[0].previous.unwrap().period, 3)
  assert_eq(original[5].evidence[0].previous.unwrap().period, 4)
  assert_eq(m.checkpoint(), saved)
  assert_eq((store.read)().unwrap().length(), 9)
  let parent = DeliveryMonitor::restore(saved).unwrap()
  let branch = DeliveryMonitor::restore(result.monitor.checkpoint()).unwrap()
  let audit : DeliveryRevisionReceipt = @json.from_json(@json.to_json(receipt))
  assert_true(parent.verify_revision(branch, correction, audit) is Ok(_))
  let cold = parent.revise(correction).unwrap()
  assert_eq(cold.receipt.reused, 0)
  assert_eq(cold.receipt.restored, 3)
  assert_eq(cold.monitor.checkpoint(), fresh.checkpoint())
  assert_eq(@json.to_json(cold.reports), @json.to_json(r))
  let another = parent.revise(correction, anchor=pin).unwrap()
  assert_true(another.receipt == receipt)
  result.monitor.apply(delivery_batch(10, [Delete(["001"])])).unwrap() |> ignore
  assert_eq((store.read)().unwrap().length(), 9)
  assert_eq(m.checkpoint(), saved)
  assert_true(m.verify_revision(result.monitor, correction, receipt) is Err(_))
  let next = delivery_batch(10, [Delete(["001"])])
  assert_eq(
    @json.to_json(branch.apply(next).unwrap()),
    @json.to_json(fresh.apply(next).unwrap()),
  )
  assert_eq(m.apply(next).unwrap().checked_links, 1)
  assert_eq((store.read)().unwrap().length(), 10)
}

///|
test "revision: conflict in suffix or cancellation leaves store and reusable anchor untouched" {
  let store = DeliveryStore::memory()
  let m = DeliveryMonitor::open(store).unwrap()
  m.apply(delivery_batch(1, [delivery_put("A"), Link(["x"], ["A"])])).unwrap()
  |> ignore
  let pin = m.anchor()
  m
  .apply_many([
    delivery_batch(2, [delivery_put("B")]),
    delivery_batch(3, [Delete(["A"])]),
    delivery_batch(4, [Unlink(["x"])]),
    delivery_batch(5, []),
  ])
  .unwrap()
  |> ignore
  let saved = m.checkpoint()
  let frames = (store.read)().unwrap()
  for bad in [Delete(["A"]), Unlink(["x"])] {
    let failed = m.revise(delivery_batch(2, [bad], revision=1), anchor=pin)
    guard failed is Err(e) else { fail("expected suffix conflict") }
    assert_true(e.has_prefix("Original frame"))
  }
  let delta = delivery_batch(2, [Link(["x"], ["B"])], revision=1)
  let mut calls = 0
  let mut rejected = false
  let aborted = m.revise(delta, anchor=pin, cancelled=() => {
    calls += 1
    rejected = m.apply(delivery_batch(6, [])) is Err(_)
    calls == 6
  })
  assert_true(aborted is Err("Delivery revision cancelled"))
  assert_true(rejected)
  assert_eq(m.checkpoint(), saved)
  assert_eq((store.read)().unwrap(), frames)
  let good = m.revise(delta, anchor=pin).unwrap()
  assert_eq(good.receipt.reused, 1)
  assert_eq(good.receipt.restored, 1)
  assert_eq(good.receipt.replayed, 3)
  assert_eq(good.reports[1].checked_links, 0)
  let other = m.revise(delivery_batch(2, [], revision=1), anchor=pin).unwrap()
  assert_eq(other.reports[1].checked_links, 1)
  assert_eq(other.reports[2].evidence[0].transition, "unverified")
  assert_eq(
    good.monitor.checkpoint(),
    m.revise(delta).unwrap().monitor.checkpoint(),
  )
  assert_eq(m.checkpoint(), saved)
  assert_eq((store.read)().unwrap(), frames)
}

///|
test "revision: exact ancestry, existing same-period revisions and isolated branches" {
  let m = DeliveryMonitor::new().unwrap()
  let first = delivery_batch(1, [delivery_put("A")])
  let early = m.anchor()
  m.apply_many([first, delivery_batch(3, [])]).unwrap() |> ignore
  let pin = m.anchor()
  m
  .apply_many([
    delivery_batch(3, [Link(["x"], ["A"])], revision=1),
    delivery_batch(5, []),
  ])
  .unwrap()
  |> ignore
  let saved = m.checkpoint()
  let key = ["A"]
  let delta = delivery_batch(3, [Delete(key)], revision=2)
  let bad = DeliveryMonitor::new().unwrap()
  bad.apply(delivery_batch(1, [delivery_put("B")])).unwrap() |> ignore
  for
    wrong in [
      bad.anchor(),
      m.anchor(),
      DeliveryMonitor::new(window=4).unwrap().anchor(),
    ] {
    assert_true(m.revise(delta, anchor=wrong) is Err(_))
  }
  for
    invalid in [
      delivery_batch(0, [], revision=1),
      delivery_batch(2, [], revision=1),
      delivery_batch(4, [], revision=1),
      delivery_batch(6, [], revision=1),
      delivery_batch(3, []),
      delivery_batch(3, [], revision=1),
      delivery_batch(3, [], revision=3),
      delivery_batch(3, [Delete(["missing"])], revision=2),
    ] {
    assert_true(m.revise(invalid) is Err(_))
  }
  let expected = m.revise(delta, anchor=early).unwrap().monitor.checkpoint()
  let fork = m
    .revise(delta, anchor=pin, cancelled=() => {
      key[0] = "mutated"
      false
    })
    .unwrap()
  assert_eq(fork.receipt.reused, 2)
  assert_eq(fork.receipt.restored, 1)
  assert_eq(fork.receipt.replayed, 1)
  assert_eq(fork.receipt.prior.revision, 1)
  assert_eq(fork.reports[0].checked_links, 1)
  assert_eq(fork.monitor.checkpoint(), expected)
  fork.reports[0].evidence[0].target[0] = "changed"
  let read = fork.monitor.batch_at(3).unwrap()
  guard read.changes[0] is Delete(k) else { fail("expected deletion") }
  k[0] = "changed"
  assert_true(fork.monitor.batch_at(-1) is Err(_))
  assert_true(fork.monitor.batch_at(5) is Err(_))
  assert_true(
    fork.monitor.batch_at(3).unwrap() ==
    delivery_batch(3, [Delete(["A"])], revision=2),
  )
  assert_eq(fork.monitor.target(["x"]).unwrap(), ["A"])
  let fix = delivery_batch(3, [delivery_put("A")], revision=3)
  let fixed = fork.monitor.revise(fix, anchor=pin).unwrap()
  assert_eq(fixed.reports[0].status, "recovered")
  assert_true(
    fork.monitor.verify_revision(fixed.monitor, fix, fixed.receipt) is Ok(_),
  )
  assert_eq(fork.monitor.checkpoint(), expected)
  assert_eq(m.checkpoint(), saved)
  assert_true(m.revise(delivery_batch(1, [], revision=1)) is Ok(_))
  let last = m
    .revise(delivery_batch(5, [], revision=1), anchor=m.anchor())
    .unwrap()
  assert_eq(last.reports.length(), 1)
  assert_eq(last.receipt.replayed, 0)
  assert_eq(last.receipt.reused, 4)
  assert_eq(last.receipt.restored, 0)
  assert_true(DeliveryMonitor::new().unwrap().revise(delta) is Err(_))
}

///|
test "revision: audit compares the requested operations and every original suffix batch" {
  let m = DeliveryMonitor::new().unwrap()
  let a = delivery_batch(1, [delivery_put("A")])
  m.apply_many([a, delivery_batch(2, []), delivery_batch(3, [])]).unwrap()
  |> ignore
  let delta = delivery_batch(1, [delivery_put("B")], revision=1)
  let fork = m.revise(delta).unwrap()
  let receipt = fork.receipt
  for
    bad in [
      { ..receipt, parent_length: 2147483647, },
      { ..receipt, parent_tail: receipt.parent_tail + 1, },
      { ..receipt, branch_tail: receipt.branch_tail + 1, },
      { ..receipt, replayed: -1, },
      { ..receipt, replayed: 3, },
      { ..receipt, reused: -1, },
      { ..receipt, restored: 2147483647, },
      { ..receipt, prior: { period: 1, revision: 1, }, },
      { ..receipt, correction: { period: 1, revision: 0, }, },
    ] {
    assert_true(m.verify_revision(fork.monitor, delta, bad) is Err(_))
  }
  let different = delivery_batch(1, [delivery_put("C")], revision=1)
  assert_true(m.verify_revision(fork.monitor, different, receipt) is Err(_))
  for
    divergent in [
      [
        delivery_batch(1, [delivery_put("C")]),
        delta,
        delivery_batch(2, []),
        delivery_batch(3, []),
      ],
      [a, delta, delivery_batch(2, []), delivery_batch(3, [delivery_put("C")])],
    ] {
    let other = DeliveryMonitor::new().unwrap()
    other.apply_many(divergent).unwrap() |> ignore
    let wrong = { ..receipt, branch_tail: other.tail, }
    assert_true(m.verify_revision(other, delta, wrong) is Err(_))
  }
}

///|
test "revision: every insertion point and earlier anchor matches an ordered replay" {
  let m = DeliveryMonitor::new(window=4, min_history=2, stable_keys=false).unwrap()
  let pins = [m.anchor()]
  let batches = []
  for t in 1..<=12 {
    let op : DeliveryChange = if t % 3 == 0 {
      Link(["x"], ["absent"])
    } else {
      Link(["x"], ["001"])
    }
    let group = if t % 4 < 2 { "north" } else { "south" }
    let b = delivery_batch(t, [delivery_put("001", group~), op])
    batches.push(b)
    m.apply(b).unwrap() |> ignore
    pins.push(m.anchor())
  }
  let saved = m.checkpoint()
  for period in 1..<=12 {
    let delta = delivery_batch(
      period,
      [Link(["x"], ["absent"]), delivery_put("001", group="west")],
      revision=1,
    )
    let ordered = batches.copy()
    ordered.insert(period, delta)
    let reference = DeliveryMonitor::new(
      window=4,
      min_history=2,
      stable_keys=false,
    ).unwrap()
    let all = reference.apply_many(ordered).unwrap()
    let expected = @json.to_json(all[period:].to_owned())
    let archive = reference.checkpoint()
    for at in 0..<=period {
      let fork = m.revise(delta, anchor=pins[at]).unwrap()
      assert_eq(fork.receipt.reused, at)
      assert_eq(fork.receipt.restored, period - at)
      assert_eq(fork.receipt.replayed, 12 - period)
      assert_eq(fork.monitor.checkpoint(), archive)
      assert_eq(@json.to_json(fork.reports), expected)
      assert_true(m.verify_revision(fork.monitor, delta, fork.receipt) is Ok(_))
    }
  }
  assert_eq(m.checkpoint(), saved)
}
