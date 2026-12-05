import os
import subprocess
import sys
from dataclasses import dataclass, field
from time import perf_counter

import numpy as np

from .dataset import slice_masks
from .tree import dump


@dataclass
class Result:
    returncode: int
    stdout: str
    stderr: str
    runtime_sec: float
    metrics: dict = field(default_factory=dict)
    error_slices: dict = field(default_factory=dict)


def execute(script, dataset, split, output, timeout, node_id=None):
    """Run a candidate in a fresh working directory with feature-only evaluation input."""
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    data = dataset.evaluation(split, node_id)
    np.savez_compressed(output / "evaluation.npz", x=data["x"])
    env = {key: value for key, value in os.environ.items() if key.upper() in
           {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR", "SYSTEMDRIVE",
            "COMSPEC", "APPDATA", "LOCALAPPDATA", "USERPROFILE", "HOME",
            "LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH"}}
    env.update(SCI_TRAIN=str((dataset.root / "train.npz").resolve()),
               SCI_EVAL=str(output / "evaluation.npz"),
               SCI_PREDICTIONS=str(output / "predictions.npy"),
               OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1", MKL_NUM_THREADS="1")
    start = perf_counter()
    try:
        child = subprocess.run([sys.executable, "-E", "-P", str(script.resolve())],
                               cwd=output, env=env, capture_output=True, timeout=timeout)
        result = Result(child.returncode, child.stdout.decode("utf-8", "replace"),
                        child.stderr.decode("utf-8", "replace"), perf_counter() - start)
    except subprocess.TimeoutExpired as exc:
        result = Result(124, (exc.stdout or b"").decode("utf-8", "replace"),
                        (exc.stderr or b"").decode("utf-8", "replace") +
                        f"\nExperiment timed out after {timeout}s.", perf_counter() - start)
    if result.returncode == 0:
        try:
            predictions = np.load(output / "predictions.npy", allow_pickle=False)
            if predictions.shape != data["y"].shape or not np.isin(predictions, [0, 1]).all():
                raise ValueError("Expected a one-dimensional array of binary predictions")
        except (OSError, ValueError, AttributeError, EOFError) as exc:
            result.returncode = 2
            result.stderr += f"\nPrediction contract error: {exc}"
        else:
            errors = predictions != data["y"]
            count = int(errors.sum())
            result.metrics = {"accuracy": 1 - count / len(errors), "errors": count, "n": len(errors)}
            dump(output / "metrics.json", result.metrics)
            if split == "diag_dev":
                cases = [{"row_id": int(data["row_id"][i]), "features": data["x"][i].tolist(),
                          "label": int(data["y"][i]), "prediction": int(predictions[i])}
                         for i in np.flatnonzero(errors)]
                for name, mask in slice_masks(data["x"], data["y"]).items():
                    size, wrong = int(mask.sum()), int(errors[mask].sum())
                    result.error_slices[name] = {"n": size, "errors": wrong,
                                                 "error_rate": wrong / size if size else None}
                dump(output / "error_cases.json", cases)
                dump(output / "error_slices.json", result.error_slices)
    (output / "stdout.txt").write_text(result.stdout, encoding="utf-8")
    (output / "stderr.txt").write_text(result.stderr, encoding="utf-8")
    dump(output / "execution.json", {"returncode": result.returncode, "runtime_sec": result.runtime_sec})
    return result
