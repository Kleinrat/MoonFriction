///|
/// Offline walkthrough for a fresh archive. Use public input files and the
/// same execution paths as the CLI. Never write to the supplied examples.
async fn replay_examples(root : String) -> Json {
  let examples = @fs.realpath(root)
  let scratch = @fs.tmpdir(prefix="moonfriction-review")
  defer @fs.remove(scratch, recursive=true, allow_missing=true)
  let shop = joined(scratch, "shop")
  @fs.mkdir(shop, permission=0o700, allow_existing=false)
  for name in ["products.csv", "orders.csv", "datapackage.json"] {
    let data = read_bytes(contained(examples, "shop/" + name), 4194304)
    @fs.write_binary(joined(shop, name), data, create_mode=CreateNew)
  }
  let manifest = joined(shop, "datapackage.json")
  let normal = validation_options([], false)
  let disk = validation_options(["--external", "--partitions", "2"], false)
  let valid = validate_package(manifest, normal)
  ensure(
    valid
    is { "ok": true, "resources": [{ "rows": 2, .. }, { "rows": 2, .. }], .. },
    "Expected the shop package to contain two products and two orders",
  )
  let state = joined(scratch, "state.json")
  let index = joined(scratch, "state.index")
  let start = build_inventory(shop, state)
  let base = property(start, "receipt")
  ignore(import_inventory(shop, state, base, index))
  let orders = joined(shop, "orders.csv")
  let text = decode(read_bytes(orders, 1048576), orders)
  ensure(text.contains("102,2,1"), "Missing order 102 in example")
  let changed = text.replace(old="102,2,1", new="102,999,1")
  @fs.write_text(orders, changed)
  let invalid = validate_package(manifest, disk)
  guard invalid
    is {
      "ok": false,
      "error_count": 1,
      "errors": [
        {
          "code": "foreign-key",
          "row": 2,
          "source": { "path": "orders.csv", "startLine": 3, .. },
          ..
        } as error,
      ],
      ..
    } else {
    raise Invalid(
      "Expected the injected orphan to be reported on orders.csv line 3",
    )
  }
  let stale = process_index(shop, index, base, VerifyAll)
  ensure(
    stale is { "ok": false, "errors": 1, .. },
    "The old receipt missed an edit",
  )
  // Authorize the simulated delivery. Integrity and domain validity are
  // independent: a complete inventory may still contain a broken link.
  let update = process_index(
    shop,
    index,
    base,
    Update({ base, files: [("orders.csv", sha(changed))], }),
  )
  let receipt = property(update, "receipt")
  let full = process_index(shop, index, receipt, VerifyAll)
  ensure(
    receipt != base &&
    update is { "checkedFiles": 1, "coverage": "selected", .. } &&
    full is { "ok": true, "coverage": "full", "checkedFiles": 3, .. },
    "Index replay failed",
  )
  let independent = build_inventory(shop, joined(scratch, "fresh.json"))
  ensure(
    property(independent, "root") == property(full, "root"),
    "Incremental root differs from full build",
  )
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
    "shop": {
      "source": "synthetic",
      "original": valid,
      "injected": error,
      "uncheckedChangeDetected": true,
      "authorizedUpdate": update,
      "fullVerification": full,
      "freshRoot": property(independent, "root"),
    },
    "stations": {
      "source": "synthetic geofield export",
      "validation": coordinates,
    },
    "football": { "source": "historical correction", "incident": incident },
  }
}
