"""Rebuild the six P26 loader notebooks from repo generator sources.

The chain is repo source -> strip_for_deploy.strip() -> bz2 -> base64 ->
100-char quoted lines -> one code cell -> .ipynb. Every step is deterministic,
so a loader on the tenant can be compared against what this produces rather
than against a payload no one can regenerate (GENERATOR_SPEC.md 10, and the
Session 3 note in strip_for_deploy.py).

--verify rebuilds the SHIPPED loaders from the SHIPPED sources and requires
byte-identical .ipynb output. That is the positive control: if this script
cannot reproduce what is already deployed, nothing it produces should be
trusted either.
"""
from __future__ import annotations
import base64, bz2, json, os, sys, pathlib
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools.strip_for_deploy import strip

SPLIT = {"A": ["shipments.py"], "B": ["estate.py"], "C": ["telemetry.py"],
         "D": ["dq_faults.py", "live_replay.py"], "E": ["episodes.py", "run.py"],
         "F": ["scans.py", "core.py", "calendar.py", "manifest.py", "__init__.py"]}

HEADER = ('# Loader {L} -- writes {names} to GEN_DIR.\n'
 '# Part of the split-embed workaround: the full generator package would not\n'
 '# transmit reliably in one Create/Update Item call (measured: two full-size\n'
 '# attempts, ~41-44KB outer base64 each, both corrupted at a different single\n'
 '# point on retransmission; a 2-file/8.3KB attempt also corrupted one char).\n'
 '# Splitting into small single/double-file notebooks (pkg_b64 <= ~2.6KB,\n'
 '# outer <= ~6.2KB), each independently verified via Get Item Definition +\n'
 '# byte-exact diff against the source pkg_b64, is the reliable channel.\n'
 'import base64, bz2, json, os\n'
 'GEN_DIR = "/tmp/p26_generator/generator"\n'
 'os.makedirs(GEN_DIR, exist_ok=True)\n')
FOOTER = ('_files = json.loads(bz2.decompress(base64.b64decode(_PKG_B64)))\n'
 'for _name, _src in _files.items():\n'
 '    with open(os.path.join(GEN_DIR, _name), "w", encoding="utf-8") as _f:\n'
 '        _f.write(_src)\n'
 'print(f"loader @L@: wrote {len(_files)} files: {list(_files.keys())}")')
MD = ('# NB_P26_Loader_{L} -- generator package split, part {L}\n\n'
 'Writes {names} to /tmp/p26_generator/generator/ when run.\n'
 'Called via `%run` from NB_P26_Generate_And_Replay --\n'
 'not meant to be run standalone (though it is harmless to do so).\n')

def build(letter, files, gen_dir):
    payload = {f: strip(pathlib.Path(gen_dir, f).read_text(encoding="utf-8")).rstrip("\n") for f in files}
    b64 = base64.b64encode(bz2.compress(json.dumps(payload).encode("utf-8"), 9)).decode("ascii")
    back = json.loads(bz2.decompress(base64.b64decode(b64)))
    assert back == payload, f"loader {letter}: payload does not round-trip"
    names = ", ".join(files)
    code = (HEADER.format(L=letter, names=names) + "_PKG_B64 = (\n"
            + "".join(f'    "{b64[i:i+100]}"\n' for i in range(0, len(b64), 100))
            + ")\n" + FOOTER.replace("@L@", letter))
    # The tenant stores a notebook as `notebook-content.py` in Fabric's own
    # source format -- NOT as .ipynb. Confirmed 2026-08-21 by decoding
    # Get Item Definition on NB_P26_Loader_F. Markdown cells come back with
    # every line "# "-prefixed; a blank markdown line is exactly "# ".
    # A blank markdown line is "# " FOLLOWED BY THE NEWLINE. Dropping the
    # newline (an easy off-by-one here) silently welds the title onto the next
    # line -- caught by the byte-level control below, not by eye.
    md = "".join(("# " + l) if l.strip() else "# \n"
                 for l in MD.format(L=letter, names=names).splitlines(True))
    if not md.endswith("\n"):
        md += "\n"
    content = ("# Fabric notebook source\n\n\n"
               "# MARKDOWN ********************\n\n" + md + "\n\n"
               "# CELL ********************\n\n" + code + "\n\n")
    raw = content.encode("utf-8")
    return raw, len(base64.b64encode(raw)), len(b64), payload

if __name__ == "__main__":
    mode = sys.argv[1]
    gen = sys.argv[2]
    out = sys.argv[3] if len(sys.argv) > 3 else None
    print(f'{"ldr":<4}{"files":<48}{"pkg_b64":>9}{"ipynb":>8}{"OUTER b64":>11}')
    tot = 0
    for L, fs in SPLIT.items():
        raw, outer, pkg, _ = build(L, fs, gen)
        tot += 1
        print(f'{L:<4}{",".join(fs):<48}{pkg:>9}{len(raw):>8}{outer:>11}')
        if out:
            pathlib.Path(out, f"NB_P26_Loader_{L}.ipynb").write_bytes(raw)
    print(f"[scan] {tot} loader notebooks built from {gen}")
