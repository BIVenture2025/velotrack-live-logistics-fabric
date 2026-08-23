"""Convert a .ipynb into Fabric's own `notebook-content.py` definition format.

THE FORMAT IS NOT GUESSED. It was read out of a working sibling on this
tenant -- `NB_P26_Generate_And_Replay`'s deployed definition, decoded
2026-08-21 -- because CORE_RULES forbids writing a schema from memory when a
delivered example can be grepped instead. What that read established:

  * the file opens `# Fabric notebook source`, then a BLANK line, then the
    notebook-level `# METADATA ********************` block;
  * the notebook METADATA carries `kernel_info` AND the lakehouse attachment
    (`default_lakehouse`, `_name`, `_workspace_id`, `known_lakehouses`).
    Without it a notebook has no default lakehouse, and a materialized lake
    view has nowhere to resolve `silver.x` to;
  * every JSON line inside a META block is prefixed `# META ` -- including the
    braces;
  * each cell is `# MARKDOWN ****` or `# CELL ****`, then a blank line, then
    the body, then TWO newlines;
  * markdown lines are `# `-prefixed and **a blank markdown line is `"# "`
    followed by its newline** -- dropping that newline welds the title onto
    the next line (Session 3 hit exactly this and only a byte-level control
    caught it);
  * each code cell is followed by its own small METADATA block naming the
    language.

Usage:
    python3 tools/ipynb_to_fabric.py in.ipynb out.content.py
"""
from __future__ import annotations

import json
import sys

STAR = "*" * 20

LAKEHOUSE = {
    "id": "577387d4-80d0-44f8-b9d8-38bbfc2f773a",
    "name": "LH_VeloTrack",
    "workspace_id": "e6b6cf3d-8107-4800-b855-007037a35718",
}


def _meta_block(obj) -> str:
    body = json.dumps(obj, indent=2)
    return "".join(f"# META {l}\n" if l.strip() else "# META\n"
                   for l in body.splitlines())


def notebook_metadata() -> str:
    return _meta_block({
        "kernel_info": {"name": "synapse_pyspark"},
        "dependencies": {
            "lakehouse": {
                "default_lakehouse": LAKEHOUSE["id"],
                "default_lakehouse_name": LAKEHOUSE["name"],
                "default_lakehouse_workspace_id": LAKEHOUSE["workspace_id"],
                "known_lakehouses": [{"id": LAKEHOUSE["id"]}],
            }
        },
    })


CELL_META = _meta_block({"language": "python", "language_group": "synapse_pyspark"})


def markdownify(text: str) -> str:
    """`# `-prefix every line; a blank line becomes '# ' PLUS its newline."""
    out = []
    for line in text.splitlines():
        out.append(("# " + line + "\n") if line.strip() else "# \n")
    return "".join(out)


def convert(nb: dict) -> str:
    parts = [f"# Fabric notebook source\n\n# METADATA {STAR}\n\n", notebook_metadata()]
    for cell in nb["cells"]:
        src = "".join(cell["source"]).rstrip("\n")
        if cell["cell_type"] == "markdown":
            parts.append(f"\n# MARKDOWN {STAR}\n\n")
            parts.append(markdownify(src))
        elif cell["cell_type"] == "code":
            parts.append(f"\n# CELL {STAR}\n\n")
            parts.append(src + "\n")
            parts.append(f"\n# METADATA {STAR}\n\n")
            parts.append(CELL_META)
        else:
            raise ValueError(f"unhandled cell type {cell['cell_type']!r}")
    return "".join(parts)


if __name__ == "__main__":
    src_path, out_path = sys.argv[1], sys.argv[2]
    nb = json.load(open(src_path, encoding="utf-8"))
    text = convert(nb)
    n_md = sum(1 for c in nb["cells"] if c["cell_type"] == "markdown")
    n_code = sum(1 for c in nb["cells"] if c["cell_type"] == "code")
    if not nb["cells"]:
        raise SystemExit(f"FATAL: {src_path} has 0 cells -- refusing to emit a notebook")
    # Structural self-check: one CELL/MARKDOWN marker per cell, one META per code cell.
    got_cells = text.count(f"# CELL {STAR}") + text.count(f"# MARKDOWN {STAR}")
    got_meta = text.count(f"# METADATA {STAR}")
    assert got_cells == len(nb["cells"]), (got_cells, len(nb["cells"]))
    assert got_meta == n_code + 1, (got_meta, n_code + 1)
    open(out_path, "w", encoding="utf-8", newline="").write(text)
    print(f"[scan] read {len(nb['cells'])} cells ({n_md} markdown, {n_code} code) from {src_path}")
    print(f"wrote {out_path}: {len(text.encode('utf-8')):,} bytes, "
          f"{got_cells} cell markers, {got_meta} metadata blocks")
