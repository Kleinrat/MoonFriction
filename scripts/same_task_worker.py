"""Run one Python adapter inside the measured process, from a fixture directory."""
import json
import sys


def duckdb_rows():
    import duckdb

    with duckdb.connect(config={"threads": 1}) as db:
        return db.execute("""
            WITH numbered AS (
                SELECT row_number() OVER () AS n, region, sku
                FROM read_csv('orders.csv', header=true, all_varchar=true)
            )
            SELECT n, region, sku FROM numbered
            ANTI JOIN read_csv('catalog.csv', header=true, all_varchar=true)
            USING (region, sku)
        """).fetchall()


def polars_rows():
    import polars as pl

    orders = pl.scan_csv("orders.csv", infer_schema=False, row_index_name="n", row_index_offset=1)
    catalog = pl.scan_csv("catalog.csv", infer_schema=False)
    return (orders.join(catalog, on=["region", "sku"], how="anti")
            .select("n", "region", "sku").collect().rows())


def frictionless_rows(size):
    from frictionless import Package

    report = Package("datapackage.json").validate(limit_errors=size + 1)
    if report.errors or [(t.name, t.stats["rows"]) for t in report.tasks] != [
            ("catalog", size // 4), ("orders", size)]:
        raise ValueError("Expected two completely validated resources")
    hits = []
    for task in report.tasks:
        for error in task.errors:
            if (task.name, error.type) != ("orders", "foreign-key"):
                raise ValueError(error.to_descriptor())
            hits.append((error.row_number - 1, *error.cells[:2]))
    if report.valid != (not hits):
        raise ValueError("Inconsistent validation status")
    return hits


if __name__ == "__main__":
    name, size = sys.argv[1:]
    if name == "frictionless":
        rows = frictionless_rows(int(size))
    else:
        rows = {"duckdb": duckdb_rows, "polars": polars_rows}[name]()
    print(json.dumps(rows, ensure_ascii=False))
