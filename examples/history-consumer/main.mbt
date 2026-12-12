///|
fn main {
  fn day(n : Int32) -> @core.VolumeSample {
    { total: n, partitions: [{ group: ["north"], count: n, }], }
  }
  let review = @core.review_volumes([day(100), day(101), day(99)], day(60)).unwrap()
  for d in review.drops {
    println("\{d.group[0]}: \{d.observed} rows, alert=\{d.alert}")
  }
}
