///|
priv suberror HostError {
  Invalid(String)
}

///|
fn ensure(ok : Bool, message : String) -> Unit raise HostError {
  if !ok {
    raise Invalid(message)
  }
}

///|
fn parse_strict(text : String, source : String) -> Json raise HostError {
  match @api.parse_control_json(text) {
    Ok(value) => value
    Err(message) => raise Invalid(source + ": " + message)
  }
}

///|
fn shape(
  value : Json,
  fields : Array[String],
  label : String,
) -> Unit raise HostError {
  guard value is Object(props) &&
    props.length() == fields.length() &&
    fields.iter().all(k => props.contains(k)) else {
    raise Invalid(label + ": expected exactly " + fields.join(", "))
  }
}

///|
fn command_help() -> String {
  [
    "moonfriction replay [EXAMPLES_DIR]", "moonfriction validate PACKAGE.json [--profile-schemas FILE | --bind-hidden NAME ...] [--external] [--memory-mib N] [--temp-dir DIR]",
    "moonfriction validate-schema SCHEMA.json DATA.csv [--dialect FILE] [--external]",
    "  validation input: [--strict | --compat-frictionless | --reference-frictionless]",
    "  Default (--compat-frictionless) warns about unpadded dates, ambiguous date order, missing time zones and standalone TopoJSON geometries.",
    "  --strict enforces the original field rules. --reference-frictionless uses four-digit years and recovers two CSV quote errors with warnings.",
    "  --pattern-mode xsd|python overrides patterns only (default xsd, python for --reference-frictionless).",
    "  external sort: [--partitions N] [--errors-jsonl FILE]", "  validation output: [--format json|text|sarif] [--max-errors N]",
    "moonfriction infer DATA.csv [--schema-only]", "moonfriction csv diff OLD NEW --key ID [--key ...]",
    "moonfriction csv impact OLD_PARENT NEW_PARENT OLD_CHILD NEW_CHILD --parent-key K --child-key K --ref FK",
    "moonfriction csv trace PLAN.json", "moonfriction csv lineage PLAN.json", "moonfriction csv events MASTER DETAILS RULE.json [--previous OLD_MASTER OLD_DETAILS [--require-coverage]]",
    "moonfriction shards index DIR STATE.json --expect RECEIPT --out INDEX", "moonfriction shards verify-index DIR INDEX --expect RECEIPT [--paths LIST.json]",
    "moonfriction shards edit-index DIR INDEX --trusted-changes PLAN.json", "moonfriction shards update-index DIR INDEX --trusted-changes CHANGES.json",
    "moonfriction shards prove-index DIR INDEX --expect RECEIPT --path FILE", "moonfriction shards export-index DIR INDEX --expect RECEIPT --out NEXT.json",
    "moonfriction shards build DIR STATE.json", "moonfriction shards verify DIR STATE.json --expect RECEIPT [--paths LIST.json]",
    "moonfriction shards update DIR STATE.json --trusted-changes CHANGES.json --out NEXT.json",
    "moonfriction shards prove DIR STATE.json --expect RECEIPT --path FILE", "moonfriction shards check-proof FILE PROOF.json --expect RECEIPT --path NAME",
  ].join("\n")
}

///|
async fn dispatch(args : ArrayView[String]) -> Json {
  match args {
    ["replay"] => replay_examples("examples")
    ["replay", root] => replay_examples(root)
    ["csv", "impact", .. rest] => compare_impact(rest)
    ["csv", "trace", plan] => graph_report(plan, false)
    ["csv", "lineage", plan] => graph_report(plan, true)
    ["csv", "events", master, details, rule] => audit(master, details, rule)
    ["csv", "events", master, details, rule, "--previous", pm, pd] =>
      audit(master, details, rule, previous=Some((pm, pd)))
    [
      "csv",
      "events",
      master,
      details,
      rule,
      "--previous",
      pm,
      pd,
      "--require-coverage",
    ] =>
      audit(
        master,
        details,
        rule,
        previous=Some((pm, pd)),
        require_coverage=true,
      )
    ["shards", .. rest] => shards(rest)
    _ => raise Invalid(command_help())
  }
}

///|
async fn main {
  try {
    let args = @env.args()[1:]
    if args is ["--help"] || args is ["-h"] {
      @stdio.stdout.text.write(command_help() + "\n")
    } else if args is ["--version"] {
      @stdio.stdout.text.write("moonfriction 0.46.1\n")
    } else if args is ["csv", "diff", .. rest] {
      let report = compare_versions(rest)
      write_diff(report, text => @stdio.stdout.text.write(text))
      @env.exit(if report.is_clean() { 0 } else { 1 })
    } else {
      let mut render = "json"
      let mut origin = "."
      let output = match args {
        ["validate", package_file, .. options] => {
          let flags = validation_options(options, false)
          render = flags.format
          origin = directory(package_file)
          validate_package(package_file, flags)
        }
        ["validate-schema", schema, data, .. options] => {
          let flags = validation_options(options, true)
          ensure(
            !data.has_suffix("/") &&
            !(@path.sep == '\\' && data.has_suffix("\\")),
            "Expected a CSV filename without a trailing separator: " + data,
          )
          render = flags.format
          origin = directory(data)
          validate_schema(schema, data, flags)
        }
        ["infer", data] => infer_csv(data)
        ["infer", data, "--schema-only"] => {
          render = "schema"
          infer_csv(data)
        }
        _ => dispatch(args)
      }
      guard output is Object(fields) && fields.get("ok") is Some(ok) else {
        raise Invalid("Invalid response from the MoonBit API")
      }
      if fields.get("complete") is Some(False) {
        @stdio.stderr.text.write(output.stringify() + "\n")
        @env.exit(2)
      }
      @stdio.stdout.text.write(render_report(output, render, origin) + "\n")
      @env.exit(if ok is True { 0 } else { 1 })
    }
  } catch {
    error => {
      let message = match error {
        Invalid(text) => text
        _ => error.to_string()
      }
      let result : Json = { "ok": false, "complete": false, "message": message }
      @stdio.stderr.text.write(result.stringify() + "\n") catch {
        _ => ()
      }
      @env.exit(2)
    }
  }
}
