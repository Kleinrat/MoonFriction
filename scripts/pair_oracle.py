"""Reconstruct the entire event decision sequence in independent DuckDB SQL."""

from pathlib import Path
import hashlib
import json


def check(cache, cuts, result):
    import duckdb

    if duckdb.__version__ != "1.3.2":
        raise ValueError("Replay requires duckdb==1.3.2")
    with duckdb.connect() as db:
        db.execute("SET threads=2; SET preserve_insertion_order=true")
        db.execute("""CREATE TABLE states(t INTEGER,kind VARCHAR,d VARCHAR,l VARCHAR,r VARCHAR,decision VARCHAR,
                       ps INTEGER,n INTEGER,left_n INTEGER,right_n INTEGER,left_score BIGINT,right_score BIGINT)""")
        for i, c in enumerate(cuts):
            for name, view in [
                ("results.csv", "matches"),
                ("goalscorers.csv", "goals"),
                ("shootouts.csv", "kicks"),
            ]:
                digest = c["files"][name]
                f = Path(cache) / digest
                if hashlib.sha256(f.read_bytes()).hexdigest() != digest:
                    raise ValueError("Input digest mismatch")
                db.execute(
                    f"""CREATE OR REPLACE TEMP TABLE {view} AS
                  SELECT * FROM read_csv(?,header=true,all_varchar=true,delim=',',quote='"',escape='"',
                  parallel=false,strict_mode=true,allow_quoted_nulls=false)""",
                    [str(f)],
                )
            records = [
                db.execute("SELECT count(*) FROM " + t).fetchone()[0]
                for t in ("matches", "goals", "kicks")
            ]
            checkpoint = result["observations"][i]
            if records != checkpoint["records"]:
                raise ValueError(("source totals", c["month"], records))
            db.execute("""CREATE OR REPLACE TEMP TABLE summary AS
              SELECT date d, home_team l,away_team r,count(*) ps,
                     min(try_cast(home_score AS BIGINT)) ls,min(try_cast(away_score AS BIGINT)) rs
              FROM matches WHERE date<>'' AND home_team<>'' AND away_team<>'' GROUP BY ALL""")
            if (
                db.execute("SELECT count(*) FROM summary WHERE ps>1").fetchone()[0]
                != checkpoint["ambiguous"]
            ):
                raise ValueError("Duplicate master keys differ")
            for table, actor, family in [
                ("goals", "team", "goal_parent"),
                ("kicks", "winner", "shootout_parent"),
            ]:
                db.execute(f"""CREATE OR REPLACE TEMP TABLE grouped AS
                    SELECT date d,home_team l,away_team r,count(*) n,
                    count(*) FILTER(WHERE {actor}=home_team) a,count(*) FILTER(WHERE {actor}=away_team) b
                    FROM {table} WHERE date<>'' AND home_team<>'' AND away_team<>'' GROUP BY ALL""")
                db.execute(
                    f"""INSERT INTO states SELECT ?, '{family}', d,l,r,
                     CASE WHEN ps IS NULL THEN 'flag' WHEN ps>1 THEN 'unknown' ELSE 'ok' END,
                     coalesce(ps,0),n,a,b,ls,rs FROM grouped LEFT JOIN summary USING(d,l,r)""",
                    [i],
                )
                rule = "total" if table == "goals" else "winner"
                predicate = (
                    """
                    WHEN n<>a+b OR ls IS NULL OR rs IS NULL THEN 'unknown'
                    WHEN a>ls OR b>rs THEN 'flag' WHEN a<ls OR b<rs THEN 'review'"""
                    if table == "goals"
                    else "WHEN a+b<>n THEN 'flag'"
                )
                db.execute(
                    f"""INSERT INTO states SELECT ?, '{rule}', d,l,r,
                     CASE WHEN ps IS DISTINCT FROM 1 OR l=r THEN 'unknown'
                     {predicate} ELSE 'ok' END,coalesce(ps,0),n,a,b,ls,rs
                     FROM grouped LEFT JOIN summary USING(d,l,r)""",
                    [i],
                )
            monthly = dict(
                db.execute(
                    """SELECT kind||'/'||decision,count(*) FROM states WHERE t=? GROUP BY ALL""", [i]
                ).fetchall()
            )
            cells = db.execute(
                "SELECT kind,d,l,r,decision FROM states WHERE t=? ORDER BY 1,2,3,4,5", [i]
            ).fetchall()
            fingerprint = hashlib.sha256(
                json.dumps(cells, ensure_ascii=False, separators=(",", ":")).encode()
            ).hexdigest()
            if fingerprint != checkpoint["states_sha256"]:
                raise ValueError(("individual states differ", c["month"]))
            if monthly != checkpoint["states"]:
                raise ValueError(("state counts", c["month"], monthly, checkpoint["states"]))
        # An anti-join, not just lag(), distinguishes a reappearance after a
        # missing month. Complete the calendar to preserve absent keys.
        db.execute("""CREATE TEMP TABLE starts AS SELECT c.* FROM states c ANTI JOIN states p
           ON c.kind=p.kind AND c.d=p.d AND c.l=p.l AND c.r=p.r AND c.t=p.t+1
           AND p.decision IN ('flag','review') WHERE c.t>0 AND c.decision IN ('flag','review')""")
        sql = """WITH futures AS (
          SELECT s.t,s.kind,s.d,s.l,s.r,s.decision,s.ps,s.n,s.ahead,f.decision future
          FROM (SELECT * FROM starts CROSS JOIN range(1,4) horizon(ahead)) s
          LEFT JOIN states f ON f.t=s.t+s.ahead AND (f.kind,f.d,f.l,f.r)=(s.kind,s.d,s.l,s.r)
        ) SELECT t,kind,d,l,r,decision,ps,n,
          CASE WHEN t+3>=? THEN 'censored'
               WHEN count(*) FILTER(WHERE future='ok')>0 THEN 'restored'
               WHEN count(future)<3 OR bool_or(future='unknown') THEN 'unknown'
               ELSE 'persistent' END outcome,
          CASE WHEN t+3<? THEN min(ahead) FILTER(WHERE future='ok') END delay
          FROM futures GROUP BY t,kind,d,l,r,decision,ps,n ORDER BY 1,2,3,4,5"""
        oracle = db.execute(sql, [len(cuts), len(cuts)]).fetchall()
        actual = sorted(
            (x["start"], *x["key"], x["action"], x["parents"], x["events"], x["outcome"], x["months"])
            for x in result["incidents"]
        )
        if oracle != actual:
            raise ValueError(("calendar disagreements", set(oracle) ^ set(actual)))
        for row in result["incidents"]:
            if row["key"][0] != "total":
                continue
            values = db.execute(
                """SELECT left_n,right_n,left_score,right_score FROM starts
                 WHERE (t,kind,d,l,r)=(?,?,?,?,?)""",
                [row["start"], *row["key"]],
            ).fetchone()
            if list(values) != row["observed"] + row["declared"]:
                raise ValueError(("counts differ", values))
        return dict(
            engine="DuckDB " + duckdb.__version__,
            calendar=len(cuts),
            compared=(db.execute("SELECT count(*) FROM states").fetchone()[0]),
            incidents=len(oracle),
            mismatches=0,
        )
