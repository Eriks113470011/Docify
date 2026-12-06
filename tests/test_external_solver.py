"""CBC architecture errors must surface before expensive matching workers."""
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
import os

import pytest

from docify import external_solver as solver
from docify.benchmark_support import file_sha
from docify.external_benchmark import benchmark_external
from docify.wdc_data import prepare_wdc
from wdc_support import write_zip


def test_bad_cpu_falls_back_to_a_probed_path_solver(monkeypatch):
    pytest.importorskip("pulp")
    seen = []
    def probe(path):
        seen.append(str(path))
        if len(seen) == 1:
            raise OSError(86, "Bad CPU type in executable")
        return {"path": str(path), "sha256": "native", "version": "test"}
    monkeypatch.setattr(solver, "probe_cbc", probe)
    monkeypatch.setattr(solver.shutil, "which", lambda _: "/native/cbc")
    identity = solver.select_cbc()
    assert identity["path"] == "/native/cbc" and identity["selection"] == "PATH" and len(seen) == 2


def test_explicit_bad_cpu_path_is_not_silently_replaced(monkeypatch):
    pytest.importorskip("pulp")
    seen = []
    def probe(path):
        seen.append(str(path))
        raise OSError(86, "Bad CPU type in executable")
    monkeypatch.setattr(solver, "probe_cbc", probe)
    with pytest.raises(ValueError, match="brew install cbc"):
        solver.select_cbc("/requested/cbc")
    assert seen == ["/requested/cbc"]


@pytest.mark.parametrize("failure", ["nonzero", "missing-solution", "fractional", "missing-version"])
def test_probe_requires_a_real_integer_optimum(tmp_path, monkeypatch, failure):
    pytest.importorskip("pulp")
    binary = tmp_path / "cbc"
    binary.write_text("test CBC executable")
    binary.chmod(0o700)
    def execute(args, **kwargs):
        if failure != "missing-solution":
            path = Path(args[args.index("-solution") + 1])
            value = "1.5" if failure == "fractional" else "2"
            path.write_text(f"Optimal - objective value {value}\n 0 docify_probe_x {value} 0\n")
        return SimpleNamespace(returncode=1 if failure == "nonzero" else 0,
            stdout="not a CBC banner" if failure == "missing-version" else "Version: test\n", stderr="")
    monkeypatch.setattr(solver.subprocess, "run", execute)
    with pytest.raises(ValueError):
        solver.probe_cbc(binary)


def test_frozen_solver_mutation_is_rejected(tmp_path):
    binary = tmp_path / "cbc"
    binary.write_text("original")
    binary.chmod(0o700)
    identity = {"path": str(binary), "sha256": file_sha(binary)}
    solver.verify_cbc(identity)
    binary.write_text("changed")
    with pytest.raises(ValueError, match="Frozen CBC"):
        solver.verify_cbc(identity)


def test_solver_preflight_failure_starts_no_workers_and_creates_no_run(tmp_path, monkeypatch):
    from docify import external_benchmark as runner
    prepare_wdc(write_zip(tmp_path / "corpus.zip"), output=tmp_path / "corpus")
    monkeypatch.setattr(runner, "verify_resources", lambda _: "resources")
    monkeypatch.setattr(runner, "package_identity", lambda: {"version": "test"})
    def fail(_): raise ValueError("CBC preflight failed")
    def forbidden(*args, **kwargs): raise AssertionError("A matching worker was launched")
    monkeypatch.setattr(runner, "select_cbc", fail)
    monkeypatch.setattr(runner.subprocess, "run", forbidden)
    with pytest.raises(ValueError, match="CBC preflight"):
        benchmark_external(tmp_path / "corpus/manifest.json", resources=tmp_path / "resources", output=tmp_path / "run")
    assert not (tmp_path / "run").exists()


def test_cbc_override_requires_distribution(tmp_path):
    with pytest.raises(ValueError, match="only when valentine-distribution"):
        benchmark_external(tmp_path / "missing.json", resources=tmp_path / "missing", output=tmp_path / "run",
            external_methods=["valentine-coma-values"], cbc_path=tmp_path / "cbc")


def native_identity():
    pytest.importorskip("valentine")
    if not os.environ.get("DOCIFY_TEST_EXTERNAL_RESOURCES"):
        pytest.skip("Native CBC check uses the external-test opt-in")
    return solver.select_cbc()


def test_native_cbc_probe_and_explicit_path():
    identity = native_identity()
    assert identity["probe"] == "integer-optimum-2"
    assert identity["sha256"] == file_sha(identity["path"])
    explicit = solver.select_cbc(identity["path"])
    assert explicit == {**identity, "selection": "explicit"}


@pytest.mark.parametrize("raise_inside", [False, True])
def test_native_clustering_uses_selected_cbc_preserves_options_and_restores_factory(monkeypatch, raise_inside):
    identity = native_identity()
    import pulp
    from valentine.algorithms.distribution_based import discovery
    original, coin, calls = discovery.PULP_CBC_CMD, pulp.COIN_CMD, []
    def tracked(*args, **kwargs):
        calls.append(kwargs.copy())
        return coin(*args, **kwargs)
    monkeypatch.setattr(pulp, "COIN_CMD", tracked)
    with pytest.raises(RuntimeError) if raise_inside else nullcontext():
        with solver.configured_cbc(identity):
            if raise_inside:
                raise RuntimeError("deliberate worker failure")
            vertices = [1, 2, 3]
            edges = {a: {b: 1 if (a, b) in {(1, 2), (2, 1)} else -1
                for b in vertices if b != a} for a in vertices}
            decisions = discovery.correlation_clustering_pulp(vertices, edges)
            assert decisions[1, 2] == decisions[2, 1] == 0
            assert decisions[1, 3] == decisions[3, 1] == 1
    assert discovery.PULP_CBC_CMD is original
    if not raise_inside:
        assert calls == [{"path": identity["path"], "msg": False, "options": ["RandomS", "42"]}]
