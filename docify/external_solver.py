"""Select and verify CBC without changing Valentine's optimization model."""
from __future__ import annotations

from contextlib import contextmanager
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory

from .benchmark_support import file_sha


def probe_cbc(path):
    """Actually solve a tiny integer model; executable permission is insufficient."""
    import pulp
    path = Path(path).expanduser().resolve(strict=True)
    if not path.is_file() or not os.access(path, os.X_OK):
        raise ValueError("CBC path must be an executable file")
    before = file_sha(path)
    with TemporaryDirectory(prefix="docify-cbc-") as folder:
        model_path, solution_path = Path(folder) / "probe.mps", Path(folder) / "probe.sol"
        model = pulp.LpProblem("DocifyCBCProbe", pulp.LpMinimize)
        value = pulp.LpVariable("docify_probe_x", lowBound=0, cat=pulp.LpInteger)
        model += value
        model += value >= 1.5
        model.writeMPS(str(model_path))
        process = subprocess.run([str(path), str(model_path), "-RandomS", "42", "-solve",
            "-solution", str(solution_path), "-quit"], capture_output=True, text=True, timeout=10)
        if process.returncode or not solution_path.is_file():
            raise ValueError(f"CBC probe failed (exit {process.returncode}): {(process.stderr or process.stdout)[-1000:]}")
        solution = solution_path.read_text(encoding="utf-8").splitlines()
        values = [float(parts[i + 1]) for line in solution[1:] if (parts := line.split())
            for i, token in enumerate(parts[:-1]) if token == "docify_probe_x"]
        if not solution or not solution[0].startswith("Optimal") or values != [2.]:
            raise ValueError("CBC probe did not return the required integer optimum")
        version = re.search(r"Version:\s*([^\r\n]+)", process.stdout)
        if version is None or file_sha(path) != before:
            raise ValueError("Cannot identify a stable CBC executable")
    return {"path": str(path), "sha256": before, "version": version.group(1).strip(),
        "integration": "pulp.COIN_CMD", "probe": "integer-optimum-2"}


def select_cbc(path=None):
    import pulp
    if path is not None:
        candidates = [(path, "explicit")]
    else:
        candidates = [(pulp.PULP_CBC_CMD.pulp_cbc_path, "bundled")]
        if found := shutil.which("cbc"):
            candidates.append((found, "PATH"))
    failures = []
    for candidate, selection in candidates:
        try:
            return {**probe_cbc(candidate), "selection": selection}
        except (OSError, ValueError, subprocess.TimeoutExpired) as error:
            failures.append(f"{selection}: {error}")
    raise ValueError("DistributionBased needs a runnable CBC solver. On Apple Silicon, run 'brew install cbc' "
        "and pass --cbc /opt/homebrew/bin/cbc (or the path from 'brew --prefix cbc'). "
        "No benchmark workers were started. " + "; ".join(failures))


def verify_cbc(identity):
    path = Path(identity["path"])
    if not path.is_file() or not os.access(path, os.X_OK) or file_sha(path) != identity["sha256"]:
        raise ValueError("Frozen CBC executable changed or is unavailable")


@contextmanager
def configured_cbc(identity):
    """Scope the binary redirect to Valentine's CBC factory, then restore it."""
    import pulp
    from valentine.algorithms.distribution_based import discovery
    verify_cbc(identity)
    original = discovery.PULP_CBC_CMD

    def solver(*args, **kwargs):
        return pulp.COIN_CMD(*args, path=identity["path"], **kwargs)

    discovery.PULP_CBC_CMD = solver
    try:
        yield
        verify_cbc(identity)
    finally:
        discovery.PULP_CBC_CMD = original
