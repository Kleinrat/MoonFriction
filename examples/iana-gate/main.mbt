///|
/// The contract covers only the two inputs used in this join.
let contract =
  #|{"resources":[
  #|  {"name":"countries","path":"countries.csv","schema":{
  #|    "fields":[{"name":"country"},{"name":"name","constraints":{"required":true}}],
  #|    "primaryKey":"country"}},
  #|  {"name":"memberships","path":"memberships.csv","schema":{
  #|    "fields":[{"name":"zone"},{"name":"country"}],
  #|    "primaryKey":["zone","country"],
  #|    "foreignKeys":[{"fields":"country","reference":{"resource":"countries","fields":"country"}}]}}
  #|]}

///|
/// Use the checked cells directly. Inferring types again could collapse "001" into "1".
fn frame(table : @core.Table) -> @moonframe.DataFrame raise {
  let fields = table.fields.map(f => @moonframe.Field(f.name, String))
  let rows : Array[Array[@moonframe.Scalar]] = table.rows.map(row => {
    row.map(cell => {
      match cell {
        TextValue(text) => String(text)
        _ => abort("Expected a required string field")
      }
    })
  })
  @moonframe.DataFrame::from_rows(@moonframe.Schema(fields), rows)
}

///|
fn main {
  let inputs = ["countries", "memberships"].map(name => {
    let csv = @fs.read_file_to_string(name + ".csv")
    match @core.input_from_csv(name, csv) {
      Ok(table) => table
      Err(message) => fail(message)
    }
  })
  let report = @core.validate_package(
    @core.parse_descriptor(contract).unwrap(),
    inputs,
  )
  if !report.valid() {
    println(@json.to_json(report.errors).stringify())
    @env.exit(1)
  }
  let countries = frame(report.tables[0])
  let memberships = frame(report.tables[1])
  let key = @moonframe.col("country")
  let counts = memberships
    .join(countries, @moonframe.JoinOptions::on([key], how=Inner))
    .group_by([key, @moonframe.col("name")])
    .agg([@moonframe.col("zone").count().with_alias("zones")])
    .sort([(key, false, false)])
  let rows = counts
    .rows()
    .map(row => {
      guard row is [String(code), String(name), Int(n)] else {
        abort("Unexpected aggregate schema")
      }
      (code, name, n.to_int())
    })
  println(@json.to_json(rows).stringify())
}
