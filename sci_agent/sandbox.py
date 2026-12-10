import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
from dataclasses import dataclass, field
from time import perf_counter

from .tree import dump


_INHERITED = {
    "PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR", "SYSTEMDRIVE", "COMSPEC",
    "APPDATA", "LOCALAPPDATA", "USERPROFILE", "HOME", "LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH",
}
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


@dataclass
class Result:
    returncode: int
    stdout: str
    stderr: str
    runtime_sec: float
    results: dict | None = None
    figures: list = field(default_factory=list)


def _nonfinite(token):
    raise ValueError(f"Invalid JSON number {token}")


def _read_outputs(output, expected_metric, final_stage):
    path = output / "results.json"
    if path.is_symlink() or not path.is_file():
        raise ValueError("results.json is missing")
    results = json.loads(path.read_text(encoding="utf-8"), parse_constant=_nonfinite)
    if not isinstance(results, dict):
        raise ValueError("results.json must contain an object")
    for key in ("main_table", "ablation_table") if final_stage else ("main_table",):
        rows = results.get(key)
        if not isinstance(rows, list) or not rows or not all(
            isinstance(row, dict) and row and all(
                value is None or isinstance(value, (str, bool, int)) or
                isinstance(value, float) and math.isfinite(value)
                for value in row.values()
            ) for row in rows
        ):
            raise ValueError(f"{key} must contain one or more rows of scalar values")
    failure = results.get("failure_analysis")
    if not isinstance(failure, (str, list, dict)) or not failure:
        raise ValueError("failure_analysis must describe observed failures")
    metric = results.get("primary_metric")
    if not isinstance(metric, dict):
        raise ValueError("primary_metric must contain name, direction, and value")
    name, direction, value = (metric.get(key) for key in ("name", "direction", "value"))
    if (not isinstance(name, str) or not name.strip() or direction not in ("max", "min") or
            type(value) not in (int, float) or not math.isfinite(value)):
        raise ValueError("primary_metric requires a name, min/max direction, and a finite value")
    if "benchmark" in metric and (not isinstance(metric["benchmark"], str) or not metric["benchmark"]):
        raise ValueError("primary_metric.benchmark must be a nonempty identifier")
    if expected_metric and any(metric.get(key) != expected_metric[key]
                               for key in ("name", "direction", "benchmark") if key in expected_metric):
        raise ValueError("Primary metric or benchmark changed")
    json.dumps(results, allow_nan=False)
    figures = output / "figures"
    if figures.is_symlink():
        raise ValueError("figures/ must be a local directory")
    pngs = sorted(figures.glob("*.png"))
    if final_stage and len(pngs) < 2:
        raise ValueError("Expected at least two PNGs in figures/")
    for png in pngs:
        if png.name == "search_tree.png":
            raise ValueError("search_tree.png is reserved for the recorded search graph")
        if not re.fullmatch(r"[A-Za-z0-9][\w.-]*\.png", png.name, re.ASCII) or not png.is_file() or png.is_symlink():
            raise ValueError(f"Invalid figure path: {png.name}")
        with png.open("rb") as stream:
            header = stream.read(24)
            if len(header) != 24 or header[:16] != _PNG_MAGIC + b"\x00\x00\x00\x0dIHDR":
                raise ValueError(f"Invalid PNG image: {png.name}")
            width, height = struct.unpack(">II", header[16:])
            if not width or not height or (final_stage and (width < 1200 or height < 700)):
                raise ValueError(f"Figure must be at least 1200 by 700 pixels: {png.name}")
    return results, pngs


def _decode(value):
    return (value or b"").decode("utf-8", "replace")


def execute(script, output, timeout, *, expected_metric=None, final_stage=True):
    """Run one attempt in its own working directory and check its artifact contract."""
    output = output.resolve()
    if output.exists():
        shutil.rmtree(output)
    output.mkdir(parents=True)
    mpl_dir = output / "mpl"
    mpl_dir.mkdir(parents=True, exist_ok=True)
    (output / "figures").mkdir(parents=True, exist_ok=True)
    (mpl_dir / "matplotlibrc").write_text(
        "font.family : sans-serif\n"
        "font.sans-serif : Microsoft YaHei, SimHei, PingFang SC, Hiragino Sans GB, "
        "Noto Sans CJK SC, WenQuanYi Micro Hei, DejaVu Sans\n"
        "axes.unicode_minus : False\n", encoding="utf-8")
    env = {key: value for key, value in os.environ.items() if key.upper() in _INHERITED}
    env.update(MPLBACKEND="Agg", MPLCONFIGDIR=str(output / "mpl"),
               PYTHONUTF8="1", PYTHONIOENCODING="utf-8",
               OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1", MKL_NUM_THREADS="1")
    start = perf_counter()
    try:
        child = subprocess.run([sys.executable, "-X", "utf8", "-P", str(script.resolve())],
                               cwd=output, env=env, capture_output=True, timeout=timeout)
        result = Result(child.returncode, _decode(child.stdout), _decode(child.stderr),
                        perf_counter() - start)
    except subprocess.TimeoutExpired as exc:
        result = Result(124, _decode(exc.stdout), _decode(exc.stderr) +
                        f"\nExperiment timed out after {timeout}s.", perf_counter() - start)
    if result.returncode == 0:
        try:
            result.results, result.figures = _read_outputs(output, expected_metric, final_stage)
        except (OSError, ValueError, OverflowError) as exc:
            result.returncode = 2
            result.stderr += f"\nArtifact contract error: {exc}"
    (output / "stdout.txt").write_text(result.stdout, encoding="utf-8")
    (output / "stderr.txt").write_text(result.stderr, encoding="utf-8")
    dump(output / "execution.json", {"returncode": result.returncode, "runtime_sec": result.runtime_sec})
    return result
