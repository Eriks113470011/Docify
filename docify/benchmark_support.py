"""Small bounded I/O and process measurements shared by the offline runner."""
from __future__ import annotations

import csv
import hashlib
import importlib.metadata
import io
import json
import os
from pathlib import Path
import platform
import statistics
import subprocess
import threading
import time

MAX_REPORT_BYTES = 64 * 1024 * 1024


def file_sha(path):
    checksum = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            checksum.update(block)
    return checksum.hexdigest()


def read_json(path, limit=4 * 1024 * 1024):
    from .evaluation import strict_json
    with Path(path).open("rb") as handle:
        raw = handle.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("Benchmark JSON exceeds its byte budget")
    return strict_json(raw)


def write_json(path, value):
    path = Path(path)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def csv_text(rows, fields):
    text = io.StringIO(newline="")
    writer = csv.DictWriter(text, fieldnames=fields, extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        # Source-controlled strings must not become spreadsheet formulas.
        writer.writerow({key: "'" + value if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")) else value
            for key, value in row.items()})
    return text.getvalue()


def distribution(values):
    if not values:
        return {"samples": [], "median": None, "min": None, "max": None, "mean": None, "stdev": None}
    return {"samples": values, "median": statistics.median(values), "min": min(values), "max": max(values),
        "mean": statistics.mean(values), "stdev": statistics.stdev(values) if len(values) > 1 else None}


def environment():
    try:
        import psutil
    except ImportError as error:
        raise ValueError("Benchmark measurement needs: python3 -m pip install -e '.[benchmarks]'") from error
    process = psutil.Process()
    cpu_name = platform.processor() or None
    if platform.system() == "Linux":
        try:
            cpu_name = next(line.partition(":")[2].strip() for line in Path("/proc/cpuinfo").read_text().splitlines() if line.startswith("model name"))
        except (OSError, StopIteration):
            pass
    elif platform.system() == "Darwin":
        try:
            result = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True, timeout=5)
            if result.returncode == 0:
                cpu_name = result.stdout.strip()
        except (OSError, subprocess.TimeoutExpired):
            pass
    try:
        affinity = process.cpu_affinity()
    except (AttributeError, OSError, psutil.Error):
        affinity = None
    try:
        quota = Path("/sys/fs/cgroup/cpu.max").read_text().strip()
    except OSError:
        quota = None
    try:
        memory_limit = Path("/sys/fs/cgroup/memory.max").read_text().strip()
    except OSError:
        memory_limit = None
    packages = {}
    for name in ("psutil", "numpy", "scikit-learn", "onnxruntime", "tokenizers"):
        try:
            packages[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            packages[name] = None
    return {"python": platform.python_version(), "platform": platform.platform(), "machine": platform.machine(),
        "cpu_model": cpu_name, "logical_cpus": psutil.cpu_count(), "physical_cpus": psutil.cpu_count(logical=False),
        "host_ram_bytes": psutil.virtual_memory().total, "cpu_affinity": affinity, "cgroup_cpu_max": quota,
        "cgroup_memory_max": memory_limit,
        "packages": packages, "thread_environment": {key: os.environ.get(key) for key in
            ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "ORT_DISABLE_TELEMETRY")},
        "note": "Host RAM/CPU counts can exceed container limits; quota/affinity may be unavailable. No credentials or connection variables recorded."}


class RssSampler:
    """Sample current native-inclusive RSS, independent of inherited ru_maxrss."""
    def __init__(self, interval=.02):
        try:
            import psutil
        except ImportError as error:
            raise ValueError("Benchmark measurement needs: python3 -m pip install -e '.[benchmarks]'") from error
        self.process = psutil.Process()
        self.interval = interval
        self.lock = threading.Lock()
        self.stop_event = threading.Event()
        self.peak = self.window_peak = self.samples = 0
        self.error = None
        self.sample()
        self.start_rss = self.peak
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def sample(self):
        value = int(self.process.memory_info().rss)
        with self.lock:
            self.peak = max(self.peak, value)
            self.window_peak = max(self.window_peak, value)
            self.samples += 1
        return value

    def reset_window(self):
        value = self.sample()
        with self.lock:
            self.window_peak = value

    def _run(self):
        while not self.stop_event.wait(self.interval):
            try:
                self.sample()
            except Exception as error:
                self.error = type(error).__name__
                return

    def window(self):
        self.sample()
        if self.error:
            raise ValueError("RSS sampler failed: " + self.error)
        with self.lock:
            return self.window_peak

    def finish(self):
        self.stop_event.set(); self.thread.join(timeout=2)
        self.sample()
        if self.error:
            raise ValueError("RSS sampler failed: " + self.error)
        image_peak = None
        if platform.system() == "Linux":
            try:
                image_peak = next(int(line.split()[1]) * 1024 for line in Path("/proc/self/status").read_text().splitlines() if line.startswith("VmHWM:"))
            except (OSError, StopIteration, ValueError):
                pass
        from .evaluation import peak_rss
        return {"sampled_worker_peak_rss_bytes": self.peak, "startup_rss_bytes": self.start_rss,
            "sampling_interval_seconds": self.interval, "samples": self.samples,
            "linux_current_image_peak_rss_bytes": image_peak, "resource_lifetime_peak_rss_bytes": peak_rss(),
            "scope": "Current resident pages, including native allocations. Sampling can miss short spikes. Linux VmHWM is a separate current-image high-water mark; resource lifetime peaks can be inherited and are audit-only."}
