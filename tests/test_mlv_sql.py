"""Offline checks on the Phase 3 materialized-lake-view DDL.

WHAT THIS CAN AND CANNOT ESTABLISH -- stated up front, because a check that
does not say what it missed is the failure mode this project keeps hitting.

CAN:
  * every statement's SELECT body parses under a Spark SQL dialect;
  * the CREATE envelope has the shape the Fabric reference documents
    (learn.microsoft.com/fabric/data-engineering/materialized-lake-views/
    create-materialized-lake-view, read 2026-08-21);
  * every CONSTRAINT references only columns present in that view's OUTPUT
    schema -- Session 1's probe v1 FAILED on exactly this and its verdict had
    to be withdrawn as a probe defect;
  * no view exposes an injected-truth column;
  * views are declared in dependency order.

CANNOT:
  * validate `CREATE MATERIALIZED LAKE VIEW` itself -- it is a Fabric
    extension no offline parser knows, so the envelope is checked
    structurally, not parsed;
  * resolve column names against real Bronze tables;
  * predict refresh behaviour, partition validity or constraint drop counts.
Those need the tenant. Everything above does not.

Reference environment: CPython 3.11, sqlglot >= 25.
"""
import os
import re
import sys

import sqlglot
from sqlglot import exp

SQL_PATH = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "mlv", "P26_MLV_LAYER.sql")

FORBIDDEN = ["congestion_hit", "backlog_hit", "congestion_overlap_frac", "episode_id",
             "_truth_episodes", "dest_backlog_delay_h", "backlog_delay_h",
             "congestion_speed_drop_pct"]

raw = open(SQL_PATH, encoding="utf-8").read()
statements = [s.strip() for s in raw.split("\n-- @@") if s.strip()]
# Strip leading comment blocks from each statement.
def strip_comments(s):
    return "\n".join(l for l in s.splitlines() if not l.lstrip().startswith("--")).strip()

stmts = [strip_comments(s) for s in statements]
stmts = [s for s in stmts if s]

# Both documented forms: `CREATE OR REPLACE MATERIALIZED LAKE VIEW x` and
# `CREATE MATERIALIZED LAKE VIEW IF NOT EXISTS x`. Only the second has been
# executed on this tenant (8/8, 2026-08-21); the first is standard-SQL
# placement and is PROBED at run time by the notebook, which falls back and
# says which form the tenant accepted. Do not assert either from memory.
CREATE_RE = re.compile(
    r"^CREATE\s+(?:OR\s+REPLACE\s+)?MATERIALIZED\s+LAKE\s+VIEW\s+(?:IF\s+NOT\s+EXISTS\s+)?"
    r"(?P<name>[A-Za-z0-9_.`]+)\s*(?P<rest>.*)$", re.S | re.I)

fails = []
views = []

print(f"[test] MLV DDL -- {SQL_PATH}")
print(f"[test] CPython {sys.version.split()[0]}, sqlglot {sqlglot.__version__}")
print(f"[test] {len(stmts)} statements read from the file\n")

for i, stmt in enumerate(stmts, 1):
    m = CREATE_RE.match(stmt)
    if not m:
        fails.append((f"stmt {i}", "does not match the documented CREATE MATERIALIZED LAKE VIEW shape"))
        continue
    name = m.group("name")
    rest = m.group("rest")

    # --- split the constraint block (if any) from the AS <select>
    constraints = []
    if rest.lstrip().startswith("("):
        depth, end = 0, None
        for j, ch in enumerate(rest):
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    end = j
                    break
        if end is None:
            fails.append((name, "constraint block is never closed"))
            continue
        block = rest[rest.index("(") + 1:end]
        rest = rest[end + 1:]
        for c in re.finditer(r"CONSTRAINT\s+(\w+)\s+CHECK\s*\((.*?)\)\s*(?:ON\s+MISMATCH\s+(\w+))?\s*(?:,|$)",
                             block, re.S | re.I):
            constraints.append((c.group(1), c.group(2), (c.group(3) or "FAIL").upper()))

    partitions = re.findall(r"PARTITIONED\s+BY\s*\(([^)]*)\)", rest, re.I)
    part_cols = [p.strip() for p in (partitions[0].split(",") if partitions else [])]

    idx = re.search(r"\bAS\b\s*\n?\s*SELECT", rest, re.I)
    if not idx:
        fails.append((name, "no `AS SELECT` body found"))
        continue
    select_sql = rest[idx.start() + 2:].strip()

    # --- lexical backstop BEFORE parsing.
    # NEGATIVE CONTROL, measured 2026-08-21: sqlglot silently NORMALISES
    # `SELECT a,, b` into `SELECT a, b` at every ErrorLevel, so a parse that
    # succeeds is not evidence the SQL is well formed. These three checks
    # cover the typo classes the parser swallows. It is a backstop, not a
    # parser -- say so rather than implying the SELECT was validated.
    flat = re.sub(r"'[^']*'", "''", select_sql)             # ignore string literals
    if re.search(r",\s*,", flat):
        fails.append((name, "double comma in the SELECT list (sqlglot normalises this away silently)"))
    if re.search(r",\s*(FROM|WHERE|GROUP|ORDER)\b", flat, re.I):
        fails.append((name, "trailing comma before a clause keyword"))
    if flat.count("(") != flat.count(")"):
        fails.append((name, f"unbalanced parentheses in the body: {flat.count('(')} open, {flat.count(')')} close"))
    if select_sql.count("'") % 2:
        fails.append((name, "odd number of single quotes -- an unterminated string literal"))

    # --- the body must parse
    try:
        tree = sqlglot.parse_one(select_sql, dialect="spark")
    except Exception as e:                                   # noqa: BLE001
        fails.append((name, f"SELECT body does not parse: {type(e).__name__}: {str(e)[:120]}"))
        continue

    # --- output columns of the OUTERMOST select (constraints may only use these)
    out_cols = set()
    # For a UNION the output names come from the FIRST select, so walk to it
    # rather than reading .expressions off the set operation (which is empty).
    sel, _hops = tree, 0
    while not isinstance(sel, exp.Select) and hasattr(sel, "this") and _hops < 20:
        sel, _hops = sel.this, _hops + 1        # set operations nest left-deep
    if not isinstance(sel, exp.Select):
        fails.append((name, "no SELECT found at the head of the view body"))
        continue
    for proj in sel.expressions:
        alias = proj.alias_or_name
        if alias:
            out_cols.add(alias.lower())

    for cname, cexpr, action in constraints:
        used = {c.name.lower() for c in sqlglot.parse_one(
            f"SELECT 1 WHERE {cexpr}", dialect="spark").find_all(exp.Column)}
        missing = used - out_cols
        if missing:
            fails.append((name, f"CONSTRAINT {cname} references {sorted(missing)}, "
                                f"absent from the view's OUTPUT schema (probe v1's exact defect)"))
        if action not in ("DROP", "FAIL"):
            fails.append((name, f"CONSTRAINT {cname} has unknown ON MISMATCH action {action!r}"))

    for pc in part_cols:
        if pc.lower() not in out_cols:
            fails.append((name, f"PARTITIONED BY ({pc}) is not in the output schema"))

    # --- truth isolation
    low = select_sql.lower()
    leaked = [f for f in FORBIDDEN if f in low]
    if leaked:
        fails.append((name, f"INJECTED TRUTH LEAK: references {leaked}"))

    # Aliases are not part of the name: `silver.x AS s` is a read of silver.x.
    sources = sorted({f"{t.db}.{t.name}" if t.db else t.name
                      for t in tree.find_all(exp.Table)})
    views.append({"name": name, "n_constraints": len(constraints), "n_out_cols": len(out_cols),
                  "partitions": part_cols, "sources": sources})
    print(f"  {i}/{len(stmts)}  {name:<36} {len(out_cols):>3} cols  "
          f"{len(constraints)} constraints  {'part by ' + ','.join(part_cols) if part_cols else ''}")
    print(f"          reads: {', '.join(sources)}")

# --- dependency order: a view may only read tables/views declared before it
declared = []
for v in views:
    for s in v["sources"]:
        s_low = s.lower().strip("`")
        if s_low.startswith(("silver.", "gold.")) and s_low not in declared:
            fails.append((v["name"], f"reads {s} before it is declared -- statement order is wrong"))
    declared.append(v["name"].lower())

print()
n_silver = sum(1 for v in views if v["name"].lower().startswith("silver."))
n_gold = sum(1 for v in views if v["name"].lower().startswith("gold."))
print(f"[scan] {len(views)} views parsed: {n_silver} silver, {n_gold} gold · "
      f"{sum(v['n_constraints'] for v in views)} constraints · "
      f"{sum(v['n_out_cols'] for v in views)} output columns total")

if not views:
    raise SystemExit("[test] FATAL: parsed 0 views -- refusing to report a pass")
if not 6 <= len(views) <= 8:
    fails.append(("contract", f"{len(views)} views, outside OUTCOME_CONTRACT.md's 6-8 band"))

if fails:
    print(f"\n[test] {len(fails)} FAILURE(S):")
    for where, why in fails:
        print(f"  FAIL  {where}: {why}")
    sys.exit(1)
print(f"[test] PASS -- {len(views)}/{len(stmts)} statements, no constraint referenced a column "
      f"outside its output schema, no injected-truth column appears, order is dependency-safe")
