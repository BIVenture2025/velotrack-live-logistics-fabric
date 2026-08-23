"""Reproduce the deployed form of a generator module from its repo source.

WHY THIS EXISTS (Session 3). The 12 generator files on the tenant are NOT the
12 files in `01_Source/generator/` -- they are a docstring-and-comment-stripped
derivative, produced so each split loader notebook stays under the transport
size at which Fabric's definition-update call starts corrupting payloads
(GENERATOR_SPEC.md 10). Session 2 verified each deployment byte-exact against
*the payload it had just built*, which is a real check, but it could not show
that the payload corresponded to the repo source, because the transform that
produced it was ad hoc and existed nowhere. Two sources of truth, no mapping.

This module is that mapping. `strip(src)` is exactly
`ast.unparse(<docstrings removed>)`, which is deterministic, and running it
over the Session 2 repo sources reproduces all 12 deployed payloads
byte-for-byte -- proven by `--verify`, which is the reason to trust it rather
than an assertion that it is right.

Consequence for every future deployment: repo source -> strip() -> payload is
now a reproducible chain, so "the tenant matches the repo" is checkable rather
than assumed.
"""
from __future__ import annotations

import ast
import sys

# ---------------------------------------------------------------------------
# THE OUTPUT OF THIS MODULE IS PYTHON-VERSION-DEPENDENT. Measured 2026-08-21:
# CPython 3.10.12 unparses `for i, d in enumerate(dates)` as
# `for (i, d) in enumerate(dates)`; 3.11.15 drops the parentheses. Same AST,
# same behaviour, different bytes -- so a byte-diff of a tenant payload against
# a freshly stripped source will show spurious differences when run under a
# different interpreter than the one that built the payload.
#
# This bit the first run of --verify: 12/12 byte-identical under 3.11, then
# 5 of 8 "DIFF" under 3.10 on the same inputs, with nothing wrong on the
# tenant. A check that cannot tell "the tenant is corrupted" from "you are on a
# different Python" is worse than no check, so --verify now falls back to an
# AST comparison and says which of the two it found.
#
# The deployed P26 payloads were built under CPython 3.11. Rebuild under 3.11
# to reproduce them byte-for-byte.
# ---------------------------------------------------------------------------
REFERENCE_PYTHON = (3, 11)


class _StripDocstrings(ast.NodeTransformer):
    def _strip(self, node):
        self.generic_visit(node)
        body = node.body
        if (body and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)):
            node.body = body[1:] or [ast.Pass()]
        return node

    visit_Module = visit_ClassDef = visit_FunctionDef = visit_AsyncFunctionDef = _strip


def strip(source: str) -> str:
    """Repo source -> deployed source. Comments vanish because ast.unparse
    regenerates from the tree; docstrings are removed explicitly above."""
    tree = _StripDocstrings().visit(ast.parse(source))
    ast.fix_missing_locations(tree)
    return ast.unparse(tree) + "\n"


def semantically_equal(a: str, b: str) -> bool:
    """True when two sources differ only in docstrings, comments and layout."""
    def norm(s):
        t = _StripDocstrings().visit(ast.parse(s))
        ast.fix_missing_locations(t)
        return ast.dump(t)
    return norm(a) == norm(b)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--verify":
        import base64, bz2, json, re, pathlib
        src_root = pathlib.Path(sys.argv[2])
        nb_root = src_root / (sys.argv[3] if len(sys.argv) > 3 else "notebooks")
        here = sys.version_info[:2]
        if here != REFERENCE_PYTHON:
            print(f"  [warn] running CPython {here[0]}.{here[1]}; the deployed payloads were built "
                  f"under {REFERENCE_PYTHON[0]}.{REFERENCE_PYTHON[1]}. Byte differences below may be "
                  f"formatting only -- read the SEMA lines.")
        checked = matched = sema = 0
        for L in "ABCDEF":
            # Accept either form: Fabric's own `notebook-content.py` (what the
            # tenant actually stores, and what notebooks_deployed/ holds) or a
            # Session 2 authoring .ipynb. Both carry the same quoted payload
            # lines, so the payload is extracted the same way from either.
            cand = [nb_root / f"NB_P26_Loader_{L}.content.py",
                    nb_root / f"NB_P26_Loader_{L}.ipynb"]
            src = next((c for c in cand if c.exists()), None)
            if src is None:
                print(f"  ---- Loader {L}: no notebook found in {nb_root}")
                continue
            text = src.read_text(encoding="utf-8")
            if src.suffix == ".ipynb":
                text = "".join(json.loads(text)["cells"][1]["source"])
            b64 = "".join(m.group(1) for l in text.split("\n")
                          if (m := re.fullmatch(r'\s*"([A-Za-z0-9+/=]*)"\s*', l)))
            for name, deployed in json.loads(bz2.decompress(base64.b64decode(b64))).items():
                repo = (src_root / "generator" / name).read_text(encoding="utf-8")
                produced = strip(repo).rstrip("\n")
                checked += 1
                hit = produced == deployed.rstrip("\n")
                matched += hit
                if hit:
                    tag = "OK  "
                elif semantically_equal(deployed, repo):
                    tag = "SEMA"; sema += 1
                else:
                    tag = "DIFF"
                print(f"  {tag} Loader {L}: {name:<16} deployed={len(deployed):>6} produced={len(produced):>6}")
        real = checked - matched - sema
        print(f"\n[scan] {checked} deployed files regenerated from repo source under CPython "
              f"{here[0]}.{here[1]}: {matched} byte-identical, {sema} identical-after-parsing "
              f"(interpreter formatting only), {real} genuinely different")
        if real:
            print("       ^ a genuinely-different file means the tenant does NOT match the repo. Redeploy.")
        sys.exit(1 if real or not checked else 0)
    sys.stdout.write(strip(open(sys.argv[1], encoding="utf-8").read()))
