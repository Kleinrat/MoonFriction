///|
fn volume_day(n : Int32) -> VolumeSample {
  {
    total: n,
    partitions: if n == 0 {
      []
    } else {
      [{ group: ["a"], count: n, }]
    },
  }
}

///|
test "median and MAD for even windows and a bounded threshold" {
  let days = [volume_day(1), volume_day(5), volume_day(6), volume_day(10)]
  let normal = review_volumes(days, volume_day(3), mad_multiplier=1).unwrap()
  let v = normal.total.unwrap()
  assert_eq(v.median, 5.5)
  assert_eq(v.mad, 2.5)
  assert_false(v.alert)
  let alert = review_volumes(days, volume_day(2), mad_multiplier=1).unwrap()
  assert_true(alert.total.unwrap().alert)
  assert_eq(alert.drops.length(), 1)
  assert_false(
    review_volumes(days, volume_day(2), min_drop=4, mad_multiplier=1).unwrap().total.unwrap().alert,
  )
}

///|
test "stable total cannot mask a vanished group and sparse groups receive zeroes" {
  let a = volume_day(5)
  let b : VolumeSample = {
    total: 5,
    partitions: [{ group: ["b"], count: 5, }],
  }
  let result = review_volumes([a, b, a], b).unwrap()
  assert_false(result.total.unwrap().alert)
  assert_eq(result.drops[0].group, ["a"])
  assert_eq(result.drops[0].observed, 0)
  assert_eq(result.drops[0].mad, 0.0)
  assert_false(review_volumes([a], b).unwrap().ready)
  assert_true(
    review_volumes([a, a, a], volume_day(0)).unwrap().total.unwrap().alert,
  )
}

///|
test "volume samples cannot contain unaccounted rows, overlapping or partial groups" {
  let part : ManifestPartition = { group: ["x"], count: 1, }
  let day = volume_day(1)
  for
    invalid in [
      { total: 2, partitions: [part], },
      { total: 2, partitions: [part, part], },
      { total: 1, partitions: [{ group: [""], count: 1, }], },
      { total: 1, partitions: [{ group: ["x", "y"], count: 1, }], },
    ] {
    assert_true(review_volumes([day], invalid) is Err(_))
  }
  assert_true(review_volumes([], day, min_history=0) is Err(_))
  assert_true(review_volumes([], day, min_drop=0) is Err(_))
  assert_true(review_volumes([], day, mad_multiplier=-1) is Err(_))
}

///|
test "stable identifiers expose a replacement with identical counts" {
  let before = LookupTable::from_csv("old", "id,g\n01,a\n02,a\n03,a").unwrap()
  let after = LookupTable::from_csv("new", "id,g\n05,a\n06,a\n03,a").unwrap()
  let frames : Array[TraceTableInput] = [
    { name: "rows", before, after, keys: ["id"], },
  ]
  let day = volume_day(3)
  let report = monitor_csv_step(frames, [], ["g"], [day, day, day]).unwrap()
  assert_false(report.is_clean())
  assert_eq(report.missing.length(), 2)
  assert_eq(report.missing_sequences[0].first_key, ["01"])
  assert_true(
    monitor_csv_step(frames, [], ["g"], [day, day, day], stable_keys=false)
    .unwrap()
    .is_clean(),
  )
}

///|
test "sparse external windows preserve the in-memory score without materializing a group map" {
  for old in [[0, 0], [2, 0, 3, 1], [3, 3, 3, 3, 3], [2147483647, 2147483647]] {
    for now in [0, 1, 4, 2147483647] {
      let a = review_volume_window(old, now, mad_multiplier=1).unwrap()
      let b = review_volumes(
        old.map(n => volume_day(n)),
        volume_day(now),
        min_history=2,
        mad_multiplier=1,
      ).unwrap()
      assert_eq(a, b.total.unwrap())
    }
  }
  assert_true(review_volume_window([1], 0) is Err(_))
  assert_true(review_volume_window([0, -1], 0) is Err(_))
  assert_true(review_volume_window([1, 2], -1) is Err(_))
  assert_true(review_volume_window([1, 2], 0, min_drop=0) is Err(_))
  assert_true(review_volume_window([1, 2], 0, mad_multiplier=101) is Err(_))
  assert_true(review_volume_window(Array::make(65, 1), 0) is Err(_))
}
