///|
test "an unordered public window keeps its order and accounts for missing groups" {
  let a : @core.ManifestPartition = { group: ["north", "01"], count: 5, }
  let b : @core.ManifestPartition = { group: ["south", "01"], count: 3, }
  let prior : @core.VolumeSample = { total: 8, partitions: [b, a], }
  let zero : @core.VolumeSample = { total: 0, partitions: [], }
  let result = @core.review_volumes([prior, zero, prior], zero).unwrap()
  assert_true(prior.partitions == [b, a])
  assert_eq(result.drops.map(d => d.group), [a.group, b.group])
  assert_eq(result.drops.map(d => d.drop), [5.0, 3.0])
  assert_true(
    @core.review_volumes([], { total: 11, partitions: [b, a, b], }) is Err(_),
  )
  assert_true(
    @core.review_volumes([prior], {
      total: 1,
      partitions: [{ group: ["north"], count: 1, }],
    })
    is Err(_),
  )
}

///|
test "volume validation stays exact at the Int32 boundary and during warmup" {
  let full : @core.VolumeSample = {
    total: 2147483647,
    partitions: [{ group: ["a"], count: 2147483647, }],
  }
  let zero : @core.VolumeSample = { total: 0, partitions: [], }
  assert_eq(
    @core.review_volumes([full, full, full], zero).unwrap().drops[0].drop,
    2147483647.0,
  )
  let bad : @core.VolumeSample = {
    total: 2147483647,
    partitions: [
      { group: ["a"], count: 2147483647, },
      { group: ["b"], count: 1, },
    ],
  }
  assert_true(@core.review_volumes([], bad) is Err(_))
  assert_true(
    @core.review_volumes([], { total: -1, partitions: [], }) is Err(_),
  )
  assert_true(@core.review_volumes([], { total: 1, partitions: [], }) is Err(_))
}
