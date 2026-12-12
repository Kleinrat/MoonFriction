///|
fn delivery_put(
  id : String,
  group~ : String = "N",
  value~ : String = "v",
) -> DeliveryChange {
  Put({ key: [id], group: [group], values: [value], })
}

///|
fn delivery_batch(
  period : Int32,
  changes : Array[DeliveryChange],
  revision~ : Int32 = 0,
) -> DeliveryBatch {
  { period, revision, changes, }
}

///|
test "delivery: comparable periods, partial repair, rejection, recurrence and eviction" {
  let m = DeliveryMonitor::new(window=2, min_history=2).unwrap()
  let a = delivery_put("01")
  let b = delivery_put("1")
  let timeline = m
    .apply_many([
      delivery_batch(1, [a, b, Link(["order"], ["01"])]),
      delivery_batch(2, []),
      delivery_batch(3, [Delete(["01"]), Delete(["1"])]),
      delivery_batch(3, [a], revision=1),
      delivery_batch(4, [b]),
      delivery_batch(5, []),
      delivery_batch(6, [Delete(["01"]), delivery_put("2")]),
      delivery_batch(6, [a, Delete(["2"])], revision=1),
      delivery_batch(7, []),
    ])
    .unwrap()
  assert_eq(timeline.map(r => r.status), [
    "warming_up", "warming_up", "alert", "partial_recovery", "recovered", "normal",
    "recurring", "recovered", "normal",
  ])
  assert_eq(timeline.map(r => r.open_count), [0, 0, 5, 3, 0, 0, 2, 0, 0])
  let loss = timeline[2]
  assert_eq(loss.evidence.map(e => e.kind), [
    "broken_reference", "missing_key", "missing_key", "volume_drop", "volume_drop",
  ])
  assert_eq(loss.evidence[0].target, ["01"])
  assert_eq(loss.evidence[1].key, ["01"])
  assert_eq(loss.evidence[3].volume.unwrap().median, 2.0)
  assert_eq(loss.evidence[4].volume.unwrap().observed, 0)
  assert_eq(timeline[3].evidence[2].transition, "ongoing")
  assert_eq(timeline[4].baseline.map(p => p.period), [1, 2])
  assert_eq(timeline[6].baseline.map(p => p.period), [4, 5])
  assert_eq(timeline[6].evidence[0].transition, "recurring")
  assert_eq(timeline[6].evidence[0].previous.unwrap().period, 3)
  assert_eq(timeline[6].evidence[0].first_seen.period, 6)
  assert_eq(timeline[8].baseline.map(p => p.revision), [0, 1])
}

///|
test "delivery: unlinked pending child stays unverified until a valid link is observed" {
  let m = DeliveryMonitor::new(stable_keys=false).unwrap()
  let r = m
    .apply_many([
      delivery_batch(1, [Link(["x"], ["p"])]),
      delivery_batch(2, [Unlink(["x"])]),
      delivery_batch(3, [delivery_put("p")]),
      delivery_batch(4, [Link(["x"], ["q"])]),
      delivery_batch(5, [Link(["x"], ["p"])]),
      delivery_batch(6, [Delete(["p"])]),
    ])
    .unwrap()
  assert_eq(r.map(day => day.evidence[0].transition), [
    "opened", "unverified", "unverified", "ongoing", "resolved", "recurring",
  ])
  assert_eq(r[3].evidence[0].first_seen.period, 1)
  assert_eq(r[3].evidence[0].target, ["q"])
  assert_eq(r[4].baseline.length(), 0)
  assert_eq(r[5].baseline.length(), 1)
  assert_eq(r[5].open_count, 1)
}

///|
test "delivery: sparse edit checks only changed primary keys and affected child keys" {
  let m = DeliveryMonitor::new().unwrap()
  let changes = []
  for i in 0..<1000 {
    let k = i.to_string()
    changes.push(delivery_put(k))
    changes.push(Link([k], [k]))
  }
  m.apply(delivery_batch(1, changes)).unwrap() |> ignore
  let r = m
    .apply(
      delivery_batch(2, [
        delivery_put("6", value="edited"),
        delivery_put("7", group="S"),
        delivery_put("8"),
      ]),
    )
    .unwrap()
  assert_eq(r.updated, 2)
  assert_eq(r.moved, 1)
  assert_eq(r.added, 0)
  assert_eq(r.checked_rows, 3)
  assert_eq(r.checked_links, 0)
  assert_eq(r.sample.partitions.map(p => p.count), [999, 1])
  assert_eq(m.row(["6"]).unwrap().values, ["edited"])
  let d = m
    .apply(
      delivery_batch(3, [Delete(["3"]), Link(["3"], ["4"]), Link(["5"], ["3"])]),
    )
    .unwrap()
  assert_eq(d.checked_rows, 1)
  assert_eq(d.checked_links, 2)
  assert_eq(d.evidence[0].key, ["5"])
  assert_eq(m.target(["3"]).unwrap(), ["4"])
  let repair = m.apply(delivery_batch(4, [delivery_put("3")])).unwrap()
  assert_eq(repair.checked_links, 1)
  assert_eq(repair.status, "recovered")
}

///|
test "delivery: simultaneous parent and child operations are order independent" {
  let m1 = DeliveryMonitor::new().unwrap()
  let m2 = DeliveryMonitor::new().unwrap()
  let a : DeliveryChange = Put({
    key: ["a|b", "c"],
    group: ["N", "1"],
    values: [],
  })
  let b : DeliveryChange = Put({
    key: ["a", "b|c"],
    group: ["N", "2"],
    values: [],
  })
  let c : DeliveryChange = Link(["c", "x"], ["a", "b|c"])
  let d : DeliveryChange = Link(["c", "y"], ["a", "b|c"])
  let base = delivery_batch(1, [a, b, c, d])
  m1.apply(base).unwrap() |> ignore
  m2.apply(base).unwrap() |> ignore
  let x : DeliveryChange = Delete(["a", "b|c"])
  let y : DeliveryChange = Link(["c", "x"], ["a|b", "c"])
  let r1 = m1.apply(delivery_batch(2, [x, y])).unwrap()
  let r2 = m2.apply(delivery_batch(2, [y, x])).unwrap()
  assert_eq(@json.to_json(r1), @json.to_json(r2))
  assert_eq(r1.open_count, 2)
  assert_eq(r1.checked_links, 2)
  assert_eq(r1.evidence[0].key, ["c", "y"])
  assert_eq(r1.evidence[1].group, ["N", "2"])
}

///|
test "delivery: bad batches cannot partly change dimensions, journal or indexes" {
  let m = DeliveryMonitor::new().unwrap()
  let empty = m.checkpoint()
  assert_true(
    m.apply(
      delivery_batch(0, [Link(["k", "k"], ["a", "a"]), delivery_put("a")]),
    )
    is Err(_),
  )
  assert_eq(m.checkpoint(), empty)
  m.apply(delivery_batch(2, [delivery_put("a"), Link(["x"], ["a"])])).unwrap()
  |> ignore
  let saved = m.checkpoint()
  for
    batch in [
      delivery_batch(-1, []),
      delivery_batch(1, []),
      delivery_batch(2, []),
      delivery_batch(2, [], revision=2),
      delivery_batch(3, [], revision=1),
      delivery_batch(3, [delivery_put("b"), Delete(["unknown"])]),
      delivery_batch(3, [delivery_put("a"), Delete(["a"])]),
      delivery_batch(3, [Unlink(["x"]), Link(["x"], ["a"])]),
      delivery_batch(3, [Link([], ["a"])]),
      delivery_batch(3, [Unlink(["missing"])]),
      delivery_batch(3, [delivery_put("")]),
      delivery_batch(3, [delivery_put("b", group="")]),
      delivery_batch(3, [Put({ key: ["b"], group: ["N"], values: [], })]),
      delivery_batch(3, [Put({ key: ["b"], group: ["N", "S"], values: ["v"], })]),
      delivery_batch(3, [Link(["y"], ["a", "b"])]),
      delivery_batch(3, [Link(["z", "x"], ["a"])]),
    ] {
    assert_true(m.apply(batch) is Err(_))
    assert_eq(m.checkpoint(), saved)
  }
  assert_true(m.row(["b"]) is None)
  assert_eq(m.target(["x"]).unwrap(), ["a"])
  assert_true(DeliveryMonitor::new(window=65) is Err(_))
  assert_true(DeliveryMonitor::new(min_history=1) is Err(_))
  assert_true(DeliveryMonitor::new(window=2) is Err(_))
  assert_true(DeliveryMonitor::new(min_drop=0) is Err(_))
  assert_true(DeliveryMonitor::new(mad_multiplier=101) is Err(_))
}

///|
test "delivery: checkpoint and report ownership protect keys, values, scores and recurrence" {
  let m = DeliveryMonitor::new(window=2, min_history=2).unwrap()
  let key = ["001"]
  let group = ["南"]
  let values = ["🌊\n\""]
  let child = ["订单"]
  let first = m
    .apply(delivery_batch(1, [Put({ key, group, values, }), Link(child, key)]))
    .unwrap()
  key[0] = "x"
  child[0] = "x"
  group[0] = "x"
  values[0] = "x"
  first.sample.partitions[0].group[0] = "x"
  m.row(["001"]).unwrap().values[0] = "y"
  m.target(["订单"]).unwrap()[0] = "y"
  assert_eq(m.row(["001"]).unwrap().values[0], "🌊\n\"")
  assert_eq(m.target(["订单"]).unwrap(), ["001"])
  m.apply(delivery_batch(2, [])).unwrap() |> ignore
  let alert = m.apply(delivery_batch(3, [Delete(["001"])])).unwrap()
  alert.volume.drops[0].group[0] = "z"
  alert.evidence[0].target[0] = "z"
  alert.evidence[1].key[0] = "z"
  alert.evidence[3].volume.unwrap().group[0] = "z"
  let saved = m.checkpoint()
  let resumed = DeliveryMonitor::restore(saved).unwrap()
  assert_eq(resumed.checkpoint(), saved)
  for
    batch in [
      delivery_batch(4, []),
      delivery_batch(4, [delivery_put("001", group="南")], revision=1),
      delivery_batch(5, [Delete(["001"])]),
    ] {
    let report = m.apply(batch).unwrap()
    assert_eq(
      @json.to_json(report),
      @json.to_json(resumed.apply(batch).unwrap()),
    )
    assert_eq(report.evidence[3].group, ["南"])
  }
  assert_true(DeliveryMonitor::restore("[]") is Err(_))
  assert_true(DeliveryMonitor::restore(saved + " ") is Err(_))
  assert_true(
    DeliveryMonitor::restore(saved.replace_all(old="001", new="002")) is Err(_),
  )
  assert_true(
    DeliveryMonitor::restore(DeliveryMonitor::new().unwrap().checkpoint())
    is Ok(_),
  )
}

///|
test "delivery: append-only memory store rejects stale writers, reorders and policy changes" {
  let store = DeliveryStore::memory()
  let stale = DeliveryMonitor::open(store).unwrap()
  let writer = DeliveryMonitor::open(store).unwrap()
  let base = delivery_batch(1, [delivery_put("p")])
  writer.apply(base).unwrap() |> ignore
  assert_true(stale.apply(base) is Err(_))
  assert_true(stale.latest() is None)
  assert_true(stale.row(["p"]) is None)
  writer.apply(delivery_batch(2, [Delete(["p"])])).unwrap() |> ignore
  let latest = DeliveryMonitor::open(store).unwrap()
  assert_eq(latest.checkpoint(), writer.checkpoint())
  assert_true(DeliveryMonitor::open(store, stable_keys=false) is Err(_))
  let raw = (store.read)().unwrap()
  // A correctly checksummed frame must still satisfy all domain rules.
  let frame : DeliveryFrame = @json.from_json(@json.parse(raw[0]))
  let record = {
    ..frame.record,
    batch: delivery_batch(1, [Delete(["ghost"])]),
  }
  let invalid : DeliveryFrame = {
    record,
    checksum: delivery_checksum(@json.to_json(record).stringify()),
  }
  let changed = {
    ..frame.record,
    batch: delivery_batch(1, [delivery_put("q")]),
  }
  let other : DeliveryFrame = {
    record: changed,
    checksum: delivery_checksum(@json.to_json(changed).stringify()),
  }
  for
    bad in [
      ["{}"],
      [@json.to_json(invalid).stringify()],
      [@json.to_json(other).stringify(), raw[1]],
      [raw[1], raw[0]],
      [raw[0], raw[0]],
      [raw[0].replace_all(old="Put", new="Mut")],
      [raw[0].replace_all(old="p", new="q")],
    ] {
    let damaged : DeliveryStore = { ..store, read: () => Ok(bad), }
    assert_true(DeliveryMonitor::open(damaged) is Err(_))
  }
  raw.clear()
  assert_eq((store.read)().unwrap().length(), 2)
  let resumed = latest
    .apply(delivery_batch(2, [delivery_put("p")], revision=1))
    .unwrap()
  assert_eq(resumed.status, "recovered")
  assert_eq((store.read)().unwrap().length(), 3)
}

///|
test "delivery: independent keyed backend rolls back write faults and rejects read faults" {
  let db : Map[Int32, String] = Map([])
  let mut offline = false
  let store : DeliveryStore = {
    read: () => {
      if offline {
        return Err("unreachable")
      }
      Ok(Array::makei(db.length(), i => db[i]))
    },
    append: (expected, frame) => {
      if offline {
        return Err("write failed")
      }
      if db.length() != expected {
        return Err("conflict")
      }
      db[expected] = frame
      Ok(())
    },
  }
  let writer = DeliveryMonitor::open(store).unwrap()
  writer.apply(delivery_batch(1, [delivery_put("a")])).unwrap() |> ignore
  let saved = writer.checkpoint()
  offline = true
  let next = delivery_batch(2, [Delete(["a"]), Link(["x"], ["a"])])
  assert_true(writer.apply(next) is Err("write failed"))
  assert_eq(db.length(), 1)
  assert_eq(writer.checkpoint(), saved)
  assert_true(writer.row(["a"]) is Some(_))
  assert_true(writer.target(["x"]) is None)
  assert_true(DeliveryMonitor::open(store) is Err("unreachable"))
  offline = false
  assert_eq(writer.apply(next).unwrap().open_count, 2)
  assert_eq(db.length(), 2)
  let reader = DeliveryMonitor::open(store).unwrap()
  assert_eq(reader.checkpoint(), writer.checkpoint())
  assert_eq(db.length(), 2)
  assert_true(
    reader.apply_many([
      delivery_batch(3, [delivery_put("a")]),
      delivery_batch(3, [Delete(["a"])]),
      delivery_batch(4, [Delete(["a"])]),
    ])
    is Err(_),
  )
  assert_eq(reader.latest().unwrap().period, 3)
  assert_true(reader.row(["a"]) is Some(_))
  assert_eq(db.length(), 3)
}

///|
test "delivery: host callback cannot mutate pending data or start a nested commit" {
  let key = ["original"]
  let row : DeliveryRow = { key, group: ["g"], values: [], }
  let mut live : DeliveryMonitor? = None
  let mut rejected = false
  let store : DeliveryStore = {
    read: () => Ok([]),
    append: (_, _) => {
      key[0] = "changed"
      rejected = live.unwrap().apply(delivery_batch(2, [])) is Err(_)
      Ok(())
    },
  }
  let m = DeliveryMonitor::open(store).unwrap()
  live = Some(m)
  m.apply(delivery_batch(1, [Put(row)])).unwrap() |> ignore
  assert_true(rejected)
  assert_true(m.row(["changed"]) is None)
  assert_true(m.row(["original"]) is Some(_))
  assert_eq(m.latest().unwrap().period, 1)
}

///|
test "delivery: stable baseline ignores provisional keys and uses accepted group after moves" {
  let m = DeliveryMonitor::new().unwrap()
  let results = m
    .apply_many([
      delivery_batch(1, [delivery_put("A")]),
      delivery_batch(2, [delivery_put("B"), delivery_put("A", group="S")]),
      delivery_batch(2, [Delete(["B"]), Delete(["A"])], revision=1),
      delivery_batch(3, [delivery_put("A")]),
    ])
    .unwrap()
  assert_eq(results[2].open_count, 1)
  assert_eq(results[2].evidence[0].key, ["A"])
  assert_eq(results[2].evidence[0].group, ["N"])
  assert_eq(results[3].baseline.map(h => h.period), [1])
  assert_eq(results[3].status, "recovered")
}

///|
test "delivery: rotating identities still score volume drops and exact thresholds" {
  let m = DeliveryMonitor::new(min_drop=2, min_history=2, stable_keys=false).unwrap()
  let results = m
    .apply_many([
      delivery_batch(1, [delivery_put("a"), delivery_put("b")]),
      delivery_batch(2, []),
      delivery_batch(3, [Delete(["a"])]),
      delivery_batch(3, [Delete(["b"])], revision=1),
      delivery_batch(4, [delivery_put("c"), delivery_put("d")]),
    ])
    .unwrap()
  assert_eq(results[2].status, "normal")
  assert_eq(results[3].open_count, 2)
  assert_eq(results[3].evidence[0].kind, "volume_drop")
  assert_eq(results[4].status, "recovered")
}
