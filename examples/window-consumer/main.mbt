///|
/// Feed one group's counts, including zero when it had no deliveries.
fn main {
  let score = @core.review_volume_window([110, 112, 111, 113], 99).unwrap()
  println("window: \{score.observed} rows, alert=\{score.alert}")
}
