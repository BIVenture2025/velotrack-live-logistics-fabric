"""Execute NB_P26_Score_Late_Risk.ipynb's actual cell source (not a
reimplementation) against a fake Spark + fake Variable Library + fake mlflow,
mirroring 01_Source/tests/fake_spark.py's approach: "a fake for the ONE
interface a cell touches is cheap." Catches exactly the class of bug a
standalone reimplementation of the algorithm would miss -- e.g. the X_te
index alignment in Cell 8, or a NameError from cell-ordering mistakes.
"""
import json
import sys
import types

import numpy as np
import pandas as pd

sys.path.insert(0, "/tmp/p26/test")
from synth_shipment_features import make_shipment_features


class _FakeSparkDF:
    def __init__(self, pdf):
        self._pdf = pdf

    def toPandas(self):
        return self._pdf.copy()


class _FakeWriter:
    def __init__(self, pdf, sink):
        self._pdf = pdf
        self._sink = sink

    def format(self, _fmt):
        return self

    def mode(self, _m):
        return self

    def saveAsTable(self, name):
        self._sink[name] = self._pdf.copy()


class _FakeSparkOutDF:
    def __init__(self, pdf, sink):
        self._pdf = pdf
        self._sink = sink

    @property
    def write(self):
        return _FakeWriter(self._pdf, self._sink)


class FakeSpark:
    def __init__(self, tables, sink):
        self._tables = tables
        self._sink = sink

    def table(self, name):
        return _FakeSparkDF(self._tables[name])

    def createDataFrame(self, pdf):
        return _FakeSparkOutDF(pdf, self._sink)


class _FakeLib:
    def __init__(self, d):
        self.__dict__.update(d)


class _FakeVarLibModule:
    def __init__(self, lib):
        self._lib = lib

    def getLibrary(self, _name):
        return self._lib


class _FakeNotebookUtils:
    def __init__(self, lib):
        self.variableLibrary = _FakeVarLibModule(lib)


class _FakeMlflowRunInfo:
    run_id = "fake-run-id-000"


class _FakeMlflowRun:
    info = _FakeMlflowRunInfo()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class _FakeMlflowSklearn:
    def log_model(self, model, artifact_path, registered_model_name=None):
        pass


class _FakeMlflow:
    sklearn = _FakeMlflowSklearn()

    def set_experiment(self, name):
        self.experiment = name

    def start_run(self, run_name=None):
        return _FakeMlflowRun()

    def log_param(self, k, v):
        pass

    def log_metric(self, k, v):
        pass


def run_notebook_cells(nb_path: str):
    nb = json.load(open(nb_path, encoding="utf-8"))
    code_cells = [
        "".join(c["source"]) for c in nb["cells"] if c["cell_type"] == "code"
    ]
    assert len(code_cells) == 9, f"expected 9 code cells, found {len(code_cells)}"

    df = make_shipment_features()
    sink = {}
    fake_lib = _FakeLib({
        "lakehouse_name": "LH_VeloTrack",
        "gold_schema": "gold",
        "generator_seed": 20260820,
    })
    fake_mlflow_module = _FakeMlflow()
    fake_mlflow_module.sklearn = _FakeMlflowSklearn()
    sys.modules["mlflow"] = fake_mlflow_module  # so `import mlflow` inside a cell resolves to the fake

    glb = {
        "spark": FakeSpark({"gold.shipment_features": df}, sink),
        "notebookutils": _FakeNotebookUtils(fake_lib),
    }

    for i, src in enumerate(code_cells):
        try:
            exec(compile(src, f"<cell {i}>", "exec"), glb)
        except Exception as e:
            raise RuntimeError(f"cell {i} raised {type(e).__name__}: {e}\n---\n{src}") from e

    assert "gold.shipment_risk_scores" in sink, "Cell 7 did not write the scores table"
    scored = sink["gold.shipment_risk_scores"]
    assert len(scored) == len(df), (
        f"ROW_COUNT_MISMATCH in the executed notebook: wrote {len(scored)} vs read {len(df)}"
    )
    assert set(scored["risk_band"].unique()) <= {"High", "Medium", "Low"}
    print("phase4_summary from executed cells:", glb.get("phase4_summary"))
    print(f"gold.shipment_risk_scores written: {len(scored):,} rows, "
          f"risk_band counts: {scored['risk_band'].value_counts().to_dict()}")
    return glb


if __name__ == "__main__":
    run_notebook_cells("/tmp/p26/notebook_src/NB_P26_Score_Late_Risk.ipynb")
    print("ALL NOTEBOOK-CELL EXECUTION CHECKS PASSED")
