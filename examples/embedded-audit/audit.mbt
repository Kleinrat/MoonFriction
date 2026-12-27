///|
/// Three probes of the same synthetic shipment. A correction adds the missing
/// product. The order is a single CSV record on two physical lines.
let products = "region,id,name\nnorth,1,rice\n"

///|
let corrected : String = products + "north,001,tea\n"

///|
let orders = "order,region,sku,note\n101,north,1,gift\n102,north,001,\"split\nparcel\"\n"

///|
#derive(ToJson)
pub(all) struct AuditReport {
  source : Json
  revision : Json
  storage : Json
  failures : Array[String]
}

///|
/// Call from a host process without spawning the MoonFriction CLI. Continue
/// after a failed probe so the caller sees every failing section.
pub fn run_conformance(expected_start~ : Int32 = 3) -> AuditReport {
  let failures = []
  fn run(name : String, probe : () -> Json raise) -> Json {
    probe() catch {
      error => {
        failures.push(name + ": " + error.to_string())
        Json::null()
      }
    }
  }
  let source = run("source", () => check_source(expected_start))
  let revision = run("revision", check_revision)
  let storage = run("storage", check_storage)
  { source, revision, storage, failures, }
}

///|
fn[T] value(result : Result[T, String]) -> T raise {
  match result {
    Ok(v) => v
    Err(reason) => fail(reason)
  }
}

///|
fn check_source(expected_start : Int32) -> Json raise {
  let details = value(@core.LookupTable::from_csv("orders", orders))
  fn lookup(
    master : String,
    detail : @core.LookupTable,
  ) -> @core.LookupReport raise {
    let table = value(@core.LookupTable::from_csv("products", master))
    value(
      @core.reconcile_tables(table, ["region", "id"], detail, ["region", "sku"]),
    )
  }
  let prior = lookup(products, details)
  guard prior.matched == 1 &&
    prior.missing_reference.count == 1 &&
    prior.missing_reference.examples is [missing] &&
    missing.key == ["north", "001"] else {
    fail("expected only order 102 to have a missing product")
  }
  guard missing.lines == (expected_start, 4) else {
    fail(
      "expected order 102 on lines \{expected_start}-4, got \{missing.lines.0}-\{missing.lines.1}",
    )
  }
  let empty = orders.replace(old="north,001,", new="north,,")
  let blank = lookup(
    products,
    value(@core.LookupTable::from_csv("orders", empty)),
  )
  let fixed = lookup(corrected, details)
  guard blank.empty_reference.count == 1 &&
    blank.missing_reference.count == 0 &&
    fixed.is_clean() &&
    fixed.matched == 2 else {
    fail("empty keys must stay distinct from missing references after repair")
  }
  {
    "missing": @json.to_json(missing),
    "empty": blank.empty_reference.count,
    "matched_after": fixed.matched,
  }
}
