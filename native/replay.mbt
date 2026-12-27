///|
fn check_shop_rows(report : Json) -> Unit raise HostError {
  ensure(
    report
    is {
      "ok": true,
      "complete": true,
      "error_count": 0,
      "resources": [
        { "name": "products", "rows": 2, .. },
        { "name": "orders", "rows": 2, .. },
      ],
      ..
    },
    "Expected the shop package to contain two products and two valid orders",
  )
}

///|
fn check_shop_orphan(report : Json) -> Json raise HostError {
  guard report
    is {
      "ok": false,
      "complete": true,
      "error_count": 1,
      "errors": [
        {
          "code": "foreign-key",
          "resource": "orders",
          "field": "product_id",
          "row": 2,
          "source": { "path": "orders.csv", "startLine": 3, "endLine": 3, .. },
          ..
        } as error,
      ],
      ..
    } else {
    raise Invalid(
      "Expected the injected orphan to be reported on orders.csv line 3",
    )
  }
  error
}

///|
async fn verify_shop(
  shop : String,
  index : String,
  receipt : String,
  stale~ : Bool = false,
) -> Json {
  let report = process_index(shop, index, receipt, VerifyAll)
  ensure(
    report is { "coverage": "full", "checkedFiles": 3, .. } &&
    property(report, "receipt") == receipt,
    "Expected a full read of all three files against the supplied receipt",
  )
  if stale {
    ensure(
      report
      is {
        "ok": false,
        "errors": 1,
        "mismatches": [{ "path": "orders.csv", "reason": "checksum", .. }],
        ..
      },
      "The previous receipt must detect the change to orders.csv",
    )
  } else {
    ensure(report is { "ok": true, .. }, "Shop receipt verification failed")
  }
  report
}

///|
async fn approve_orders(
  shop : String,
  index : String,
  base : String,
  orders : String,
  fresh : String,
) -> (Json, Json, String) {
  let update = process_index(
    shop,
    index,
    base,
    Update({ base, files: [("orders.csv", sha(orders))], }),
  )
  let receipt = property(update, "receipt")
  ensure(
    receipt != base &&
    update
    is {
      "ok": true,
      "checkedFiles": 1,
      "changedFiles": 1,
      "coverage": "selected",
      ..
    },
    "Expected an updated receipt for orders.csv",
  )
  let full = verify_shop(shop, index, receipt)
  let root = property(build_inventory(shop, fresh), "root")
  ensure(
    root == property(full, "root") && root == property(update, "root"),
    "Incremental root differs from full build",
  )
  (update, full, root)
}

///|
async fn replay_shop(examples : String, scratch : String) -> Json {
  let shop = joined(scratch, "shop")
  @fs.mkdir(shop, permission=0o700, allow_existing=false)
  for name in ["products.csv", "orders.csv", "datapackage.json"] {
    let data = read_bytes(contained(examples, "shop/" + name), 4194304)
    @fs.write_binary(joined(shop, name), data, create_mode=CreateNew)
  }
  let manifest = joined(shop, "datapackage.json")
  let normal = validation_options([], false)
  let disk = validation_options(["--external", "--partitions", "2"], false)
  let state = joined(scratch, "state.json")
  let index = joined(scratch, "state.index")
  let start = build_inventory(shop, state)
  let base = property(start, "receipt")
  ignore(import_inventory(shop, state, base, index))
  let initial = verify_shop(shop, index, base)
  let valid = validate_package(manifest, normal)
  check_shop_rows(valid)
  let orders = joined(shop, "orders.csv")
  let text = decode(read_bytes(orders, 1048576), orders, strip_bom=false)
  ensure(text.contains("102,2,1"), "Missing order 102 in example")
  let changed = text.replace(old="102,2,1", new="102,999,1")
  @fs.write_text(orders, changed)
  let stale = verify_shop(shop, index, base, stale=true)
  let invalid = validate_package(manifest, disk)
  let error = check_shop_orphan(invalid)
  // Approving bytes changes the receipt. Reopen the same package to see
  // whether its business rules pass with those bytes.
  let (update, full, fresh) = approve_orders(
    shop,
    index,
    base,
    changed,
    joined(scratch, "fresh.json"),
  )
  let approved = validate_package(manifest, disk)
  ignore(check_shop_orphan(approved))
  @fs.write_text(orders, text)
  let receipt = property(update, "receipt")
  let previous = verify_shop(shop, index, receipt, stale=true)
  let (repair, verified, rebuilt) = approve_orders(
    shop,
    index,
    receipt,
    text,
    joined(scratch, "restored.json"),
  )
  ensure(
    rebuilt == property(start, "root") &&
    rebuilt != fresh &&
    property(verified, "receipt") != base,
    "Restoring the original bytes must restore the root at a new revision",
  )
  let restored = validate_package(manifest, disk)
  check_shop_rows(restored)
  {
    "source": "synthetic",
    "original": valid,
    "injected": error,
    "uncheckedChangeDetected": true,
    "authorizedUpdate": update,
    "fullVerification": full,
    "freshRoot": fresh,
    "stages": [
      { "phase": "original", "integrity": initial, "validation": valid },
      { "phase": "unapproved", "integrity": stale, "validation": invalid },
      {
        "phase": "approved",
        "update": update,
        "integrity": full,
        "freshRoot": fresh,
        "validation": approved,
      },
      {
        "phase": "restored",
        "previousVerification": previous,
        "update": repair,
        "integrity": verified,
        "freshRoot": rebuilt,
        "validation": restored,
      },
    ],
  }
}

///|
/// Offline walkthrough for a fresh archive. Use public input files and the
/// same execution paths as the CLI. Never write to the supplied examples.
async fn replay_examples(root : String) -> Json {
  let examples = @fs.realpath(root)
  let scratch = @fs.tmpdir(prefix="moonfriction-review")
  defer @fs.remove(scratch, recursive=true, allow_missing=true)
  let shop = replay_shop(examples, scratch)
  let coordinates = validate_schema(
    contained(examples, "producer/stations.schema.json"),
    contained(examples, "producer/stations.csv"),
    validation_options([], true),
  )
  ensure(
    coordinates is { "ok": true, "resources": [{ "rows": 3, .. }], .. },
    "Unexpected station data",
  )
  let goals = contained(examples, "pair-audit/goals.csv")
  let result = audit(
    contained(examples, "pair-audit/fixed.csv"),
    goals,
    contained(examples, "pair-audit/goalscorers.json"),
    previous=Some((contained(examples, "pair-audit/prior.csv"), goals)),
  )
  guard result
    is {
      "ok": true,
      "report": {
        "incidents": [
          {
            "phase": "restored",
            "before": { "declared": [4, 0], "observed": [5, 0], .. },
            "after": { "declared": [5, 0], .. },
            ..
          } as incident,
        ],
        ..
      },
      ..
    } else {
    raise Invalid("Expected a restored event total")
  }
  {
    "ok": true,
    "complete": true,
    "shop": shop,
    "stations": {
      "source": "synthetic geofield export",
      "validation": coordinates,
    },
    "football": { "source": "historical correction", "incident": incident },
  }
}
