///|
fn main {
  let issues = @moonframe.read_csv("issues.csv")
  let category = "尚无明细引用的台账编号"
  let counts = issues
    .group_by([@moonframe.col("问题分类")])
    .agg([@moonframe.col("起始行").count().with_alias("问题条数")])
  if counts.rows() != [[String(category), Int(2)]] {
    abort("Unexpected issue counts:\n" + counts.to_markdown())
  }
  let unused = issues
    .filter(@moonframe.col("问题分类").eq(@moonframe.lit_str(category)))
    .select(@moonframe.cols(["所在表", "原始编号（JSON数组）", "起始行", "结束行"]))
    .sort([(@moonframe.col("起始行"), false, false)])
  let expected : Array[Array[@moonframe.Scalar]] = [
    [String("台账"), String("[\"BV\"]"), Int(35), Int(35)],
    [String("台账"), String("[\"HM\"]"), Int(97), Int(97)],
  ]
  if unused.rows() != expected {
    abort("Unexpected identifiers or CSV locations:\n" + unused.to_markdown())
  }
  println(counts.to_markdown())
  println(unused.to_markdown())
}
