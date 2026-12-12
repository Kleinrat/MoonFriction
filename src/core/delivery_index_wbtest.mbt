///|
fn empty_projection() -> DeliveryProjection {
  { sequence: 0, head: "", rows: [], links: [], originals: [], seen: [], }
}

///|
test "indexed: keep unloaded rows in totals, isolate keys and reject broken heads" {
  let init = delivery_batch(1, [
    delivery_put("01"),
    delivery_put("1"),
    Link(["A"], ["01"]),
  ])
  let first = DeliveryMonitor::stage_index(empty_projection(), init).unwrap()
  let empty = { ..empty_projection(), head: first.head, sequence: 1, }
  let second = DeliveryMonitor::stage_index(empty, delivery_batch(2, [])).unwrap()
  assert_eq(second.report.sample.total, 2)
  assert_eq(second.report.checked_rows, 0)
  assert_eq(second.report.checked_links, 0)
  let row : DeliveryRow = { key: ["01"], group: ["N"], values: ["v"], }
  let page = {
    ..empty,
    head: second.head,
    sequence: 2,
    rows: [row],
    links: [(["A"], ["01"])],
  }
  let delta = delivery_batch(3, [Delete(["01"])])
  let third = DeliveryMonitor::stage_index(page, delta).unwrap()
  assert_eq(third.report.sample.total, 1)
  assert_eq(third.report.checked_links, 1)
  assert_eq(third.report.evidence.map(e => e.kind), [
    "broken_reference", "missing_key",
  ])
  assert_true(third.reset_originals)
  assert_eq(third.originals, [(["01"], ["N"])])
  assert_true(
    DeliveryMonitor::stage_index({ ..page, head: page.head + " ", }, delta)
    is Err(_),
  )
  assert_true(
    DeliveryMonitor::stage_index({ ..page, sequence: 1, }, delta) is Err(_),
  )
  assert_true(
    DeliveryMonitor::stage_index(page, delta, stable_keys=false) is Err(_),
  )
  assert_true(
    DeliveryMonitor::stage_index({ ..page, rows: [row, row], }, delta) is Err(_),
  )
  assert_true(
    DeliveryMonitor::stage_index(
      { ..page, rows: [{ ..row, group: ["S"], }], },
      delta,
    )
    is Err(_),
  )
  assert_true(
    DeliveryMonitor::stage_index(
      { ..page, links: page.links + page.links, },
      delta,
    )
    is Err(_),
  )
}

///|
test "indexed: projection and replay agree through an unverified child and recovery" {
  let m = DeliveryMonitor::new().unwrap()
  let mut page = empty_projection()
  let timeline = [
    delivery_batch(0, [Link(["order"], ["x"])]),
    delivery_batch(1, [Unlink(["order"])]),
    delivery_batch(2, [delivery_put("x")]),
    delivery_batch(3, [Link(["order"], ["x"])]),
  ]
  for i, b in timeline {
    let patch = DeliveryMonitor::stage_index(page, b).unwrap()
    let expected = m.apply(b).unwrap()
    assert_eq(
      @json.to_json(patch.report).stringify(),
      @json.to_json(expected).stringify(),
    )
    page = {
      ..empty_projection(),
      sequence: patch.sequence,
      head: patch.head,
      links: if i == 0 {
        [(["order"], ["x"])]
      } else {
        []
      },
      rows: if i == 2 {
        [{ key: ["x"], group: ["N"], values: ["v"], }]
      } else {
        []
      },
    }
  }
}

///|
test "indexed: empty current sample cannot hide a different group width in history" {
  let first = DeliveryMonitor::stage_index(
    empty_projection(),
    delivery_batch(1, [delivery_put("1")]),
  ).unwrap()
  let deleted = DeliveryMonitor::stage_index(
    {
      ..empty_projection(),
      sequence: 1,
      head: first.head,
      rows: [{ key: ["1"], group: ["N"], values: ["v"], }],
    },
    delivery_batch(2, [Delete(["1"])]),
  ).unwrap()
  let pair : (String, Int32) = @json.from_json(@json.parse(deleted.head))
  let state : DeliveryHead = @json.from_json(@json.parse(pair.0))
  assert_true(state.sample.partitions.is_empty())
  let page = { ..empty_projection(), sequence: 2, head: deleted.head, }
  let insert = delivery_batch(3, [delivery_put("2")])
  assert_true(DeliveryMonitor::stage_index(page, insert) is Ok(_))
  let issue = state.active[0]
  assert_eq(issue.kind, "missing_key")
  let bad = { ..state, active: [{ ..issue, key: ["1", "extra"], }, issue], }
  let text = @json.to_json(bad).stringify()
  let broken = @json.to_json((text, delivery_checksum(text))).stringify()
  assert_true(
    DeliveryMonitor::stage_index(
      { ..page, head: broken, },
      delivery_batch(3, []),
    )
    is Err("Invalid active delivery evidence"),
  )
  state.history[0].1.partitions[0].group.push("unexpected")
  let body = @json.to_json(state).stringify()
  let head = @json.to_json((body, delivery_checksum(body))).stringify()
  assert_true(
    DeliveryMonitor::stage_index({ ..page, head, }, insert)
    is Err("Invalid group width in head"),
  )
}
