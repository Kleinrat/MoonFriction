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

///|
test "indexed: the projected rows cannot use one group quota twice" {
  let first = DeliveryMonitor::stage_index(
    empty_projection(),
    delivery_batch(1, [delivery_put("01")]),
  ).unwrap()
  let row : DeliveryRow = { key: ["01"], group: ["N"], values: ["v"], }
  let page = {
    ..empty_projection(),
    head: first.head,
    sequence: 1,
    rows: [row, { ..row, key: ["02"], }],
  }
  let delta = delivery_batch(2, [])
  assert_true(
    DeliveryMonitor::stage_index(page, delta) is Err("Inconsistent indexed row"),
  )
  let ok = DeliveryMonitor::stage_index({ ..page, rows: [row], }, delta).unwrap()
  assert_eq(ok.report.sample.partitions[0].count, 1)
}

///|
test "indexed: partition chunk boundaries preserve derived v1 bytes and reject re-sealed damage" {
  let label = "雪🚀\\\"},]},\"partitions\":[\n\t"
  for n in [255, 256, 257, 512, 513] {
    let entries = Array::makei(n, i => {
      delivery_put(i.to_string(), group=label + i.to_string())
    })
    let mut page = empty_projection()
    for t in 1..<5 {
      let batch = delivery_batch(t, if t == 1 { entries } else { [] })
      let patch = DeliveryMonitor::stage_index(page, batch).unwrap()
      let raw : (String, Int32) = @json.from_json(@json.parse(patch.head))
      // Deliberately use the original full derive on both sides.
      let full : DeliveryHead = @json.from_json(@json.parse(raw.0))
      assert_eq(@json.to_json(full).stringify(), raw.0)
      assert_eq(full.sample.partitions.length(), n)
      assert_eq(full.sample.partitions[0].group, [label + "0"])
      page = { ..page, head: patch.head, sequence: patch.sequence, }
    }
    let raw : (String, Int32) = @json.from_json(@json.parse(page.head))
    assert_true(raw.0.length() > 32768)
    let next = delivery_batch(5, [])
    assert_true(DeliveryMonitor::stage_index(page, next) is Ok(_))
    for
      body in [
        raw.0.replace(old="\"count\":1", new="\"count\":1,\"count\":1"),
        raw.0.replace(old="\"count\":1", new="\"count\":1,\"extra\":0"),
        raw.0.replace(old="\"partitions\":[", new="\"partitions\": ["),
        raw.0.replace(old="\"partitions\":[", new="\"partitions\":[}"),
        raw.0[:raw.0.length() - 6].to_owned() + "\\",
      ] {
      let head = @json.to_json((body, delivery_checksum(body))).stringify()
      assert_true(
        DeliveryMonitor::stage_index({ ..page, head, }, next) is Err(_),
      )
    }
  }
}

///|
test "indexed: reject impossible identities, times and before images" {
  let first = DeliveryMonitor::stage_index(
    empty_projection(),
    delivery_batch(1, [delivery_put("a"), Link(["x", "y"], ["a"])]),
  ).unwrap()
  let second = DeliveryMonitor::stage_index(
    { ..empty_projection(), head: first.head, sequence: 1, },
    delivery_batch(2, []),
  ).unwrap()
  let row : DeliveryRow = { key: ["a"], group: ["N"], values: ["v"], }
  let page = {
    ..empty_projection(),
    head: second.head,
    sequence: 2,
    rows: [row],
    links: [(["x", "y"], ["a"])],
  }
  let delta = delivery_batch(2, [Delete(["a"])], revision=1)
  let old : DeliveryPoint = { period: 0, revision: 0, }
  for
    record in [
      ("other", ["a"], old),
      ("broken_reference", ["x", "y"], old),
      ("missing_key", [], old),
      ("missing_key", [""], old),
      ("missing_key", ["a", "b"], old),
      ("broken_reference", ["x"], old),
      ("missing_key", ["a"], { period: 1, revision: 0, }),
      ("broken_reference", ["x", "y"], { period: 1, revision: 1, }),
      ("missing_key", ["a"], { period: 2, revision: 0, }),
    ] {
    assert_true(
      DeliveryMonitor::stage_index({ ..page, seen: [record], }, delta)
      is Err("Invalid delivery occurrence"),
    )
  }
  for group in [[], ["other"]] {
    assert_true(
      DeliveryMonitor::stage_index(
        { ..page, originals: [(["a"], group)], },
        delta,
      )
      is Err("Invalid indexed baseline"),
    )
  }
  let deleted = DeliveryMonitor::stage_index(page, delta).unwrap()
  let restore = delivery_batch(2, [delivery_put("a")], revision=2)
  let broken = {
    ..page,
    sequence: 3,
    head: deleted.head,
    rows: [],
    originals: deleted.originals,
    seen: deleted.seen,
  }
  assert_true(
    DeliveryMonitor::stage_index(
      { ..broken, links: [(["x", "y"], ["b"])], },
      restore,
    )
    is Err("Invalid indexed reference"),
  )
  assert_true(
    DeliveryMonitor::stage_index(
      { ..broken, originals: [(["a"], [])], },
      restore,
    )
    is Err("Invalid indexed baseline"),
  )
  assert_true(
    DeliveryMonitor::stage_index(
      { ..broken, seen: [("missing_key", ["a"], old)], },
      restore,
    )
    is Err("Invalid delivery occurrence"),
  )
  assert_eq(
    DeliveryMonitor::stage_index(broken, restore).unwrap().report.status,
    "recovered",
  )
  let blank = DeliveryMonitor::stage_index(
    empty_projection(),
    delivery_batch(1, []),
  ).unwrap()
  assert_true(
    DeliveryMonitor::stage_index(
      {
        ..empty_projection(),
        head: blank.head,
        sequence: 1,
        originals: [(["a"], ["N", "S"])],
      },
      delivery_batch(1, [delivery_put("a")], revision=1),
    )
    is Err("Invalid indexed baseline"),
  )
}

///|
test "indexed: real occurrences survive recovery, acceptance and eviction" {
  let m = DeliveryMonitor::new(window=2, min_history=2).unwrap()
  let mut page = empty_projection()
  let timeline = [
    delivery_batch(1, [delivery_put("a"), Link(["x", "y"], ["a"])]),
    delivery_batch(2, []),
    delivery_batch(3, [Delete(["a"])]),
    delivery_batch(3, [delivery_put("a")], revision=1),
    delivery_batch(4, []),
    delivery_batch(5, [Delete(["a"])]),
    delivery_batch(5, [delivery_put("a")], revision=1),
    delivery_batch(6, [delivery_put("b")]),
    delivery_batch(6, [Delete(["b"])], revision=1),
    delivery_batch(7, []),
    delivery_batch(8, [Delete(["a"])]),
  ]
  for i, batch in timeline {
    let patch = DeliveryMonitor::stage_index(
      page,
      batch,
      window=2,
      min_history=2,
    ).unwrap()
    let expected = m.apply(batch).unwrap()
    assert_eq(
      @json.to_json(patch.report).stringify(),
      @json.to_json(expected).stringify(),
    )
    if i == 5 || i == 10 {
      assert_eq(patch.report.status, "recurring")
      assert_eq(patch.report.open_count, 4)
    }
    page = {
      sequence: patch.sequence,
      head: patch.head,
      rows: m.rows.iter().map(pair => pair.1).collect(),
      links: m.links.iter().collect(),
      originals: m.original
      .iter()
      .map(pair => (pair.0, pair.1.unwrap_or([])))
      .collect(),
      seen: m.seen.iter().map(pair => (pair.0.0, pair.0.1, pair.1)).collect(),
    }
  }
}
