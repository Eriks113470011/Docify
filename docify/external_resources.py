"""Explicit, pinned language-data preparation for offline Valentine workers."""
from __future__ import annotations

import hashlib
from importlib import metadata
from io import BytesIO
from pathlib import Path, PurePosixPath
import stat
import urllib.request
import zipfile

from .benchmark_support import file_sha, read_json, write_json
from .matching_model import digest

VALENTINE_VERSION = "1.0.0"
RESOURCES = {
    "punkt_tab": ("tokenizers", "e57f64187974277726a3417ca6f181ec5403676c717672eef6a748a7b20e0106"),
    "stopwords": ("corpora", "48c0e52d8b52546e827f53761fb30300c0ab94f70660d28bd65ba0a86270946b"),
    "wordnet": ("corpora", "cbda5ea6eef7f36a97a43d4a75f85e07fccbb4f23657d27b4ccbc93e2646ab59"),
    "omw-1.4": ("corpora", "3b941e664852f3297b6040236626065796a2aaf7d7f9eec8779a3beaa1096c2d"),
}


def resource_files(root):
    result = {}
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise ValueError("Language resources cannot contain links")
        if path.is_file():
            result[path.relative_to(root).as_posix()] = {"bytes": path.stat().st_size, "sha256": file_sha(path)}
    if not result or len(result) > 2000 or sum(v["bytes"] for v in result.values()) > 180_000_000:
        raise ValueError("Language resources exceed their file/size budget")
    return result


def extract_resource(raw, output, name, subdir, expected):
    if len(raw) > 40_000_000 or hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError(f"Pinned NLTK resource checksum mismatch: {name}")
    with zipfile.ZipFile(BytesIO(raw)) as archive:
        items = archive.infolist()
        if len(items) > 1500 or sum(i.file_size for i in items) > 120_000_000:
            raise ValueError("Expanded language archive exceeds its budget")
        names = set()
        for item in items:
            path = PurePosixPath(item.filename)
            if (path.is_absolute() or ".." in path.parts or "\\" in item.filename or
                    not path.parts or path.parts[0] != name or item.filename in names or
                    stat.S_ISLNK(item.external_attr >> 16) or item.flag_bits & 1):
                raise ValueError("Unexpected path in language archive")
            names.add(item.filename)
        archive.extractall(output / "nltk_data" / subdir)


def prepare_external_resources(output):
    output = Path(output)
    if output.exists():
        raise ValueError("Choose a new resource directory; existing files are never overwritten")
    output.mkdir(parents=True, mode=0o700)
    for name, (subdir, checksum) in RESOURCES.items():
        url = f"https://raw.githubusercontent.com/nltk/nltk_data/gh-pages/packages/{subdir}/{name}.zip"
        with urllib.request.urlopen(url, timeout=60) as response:
            if response.url != url:
                raise ValueError("Unexpected language resource redirect")
            raw = response.read(40_000_001)
        extract_resource(raw, output, name, subdir, checksum)
        (output / "archives").mkdir(exist_ok=True)
        (output / "archives" / f"{name}.zip").write_bytes(raw)
    definition = {"format": "docify.external-resources", "format_version": 1,
        "archives": {name: checksum for name, (_, checksum) in RESOURCES.items()},
        "files": resource_files(output / "nltk_data")}
    write_json(output / "resources.json", {"definition": definition, "sha256": digest(definition)})
    return {"output": str(output), "sha256": digest(definition), "files": len(definition["files"])}


def verify_resources(output):
    output = Path(output)
    payload = read_json(output / "resources.json")
    definition = payload.get("definition", {})
    if (definition.get("format") != "docify.external-resources" or definition.get("format_version") != 1 or
            definition.get("archives") != {name: checksum for name, (_, checksum) in RESOURCES.items()} or
            payload.get("sha256") != digest(definition) or
            definition.get("files") != resource_files(output / "nltk_data")):
        raise ValueError("Prepared language resources changed; prepare a new bundle")
    trusted_files = {}
    for name, (subdir, checksum) in RESOURCES.items():
        archive_path = output / "archives" / f"{name}.zip"
        if archive_path.is_symlink() or file_sha(archive_path) != checksum:
            raise ValueError("Pinned language archive changed")
        with zipfile.ZipFile(archive_path) as archive:
            for item in archive.infolist():
                if not item.is_dir():
                    trusted_files[f"{subdir}/{item.filename}"] = {"bytes": item.file_size,
                        "sha256": hashlib.sha256(archive.read(item)).hexdigest()}
        if not (output / "nltk_data" / subdir / name).is_dir():
            raise ValueError("Incomplete language resource bundle")
    if trusted_files != definition["files"]:
        raise ValueError("Language files do not match the pinned archives")
    return payload["sha256"]


def package_identity():
    try:
        package = metadata.distribution("valentine")
    except metadata.PackageNotFoundError as error:
        raise ValueError("Install external matchers: python3 -m pip install -e '.[external,benchmarks]'") from error
    if package.version != VALENTINE_VERSION:
        raise ValueError(f"External comparison requires valentine=={VALENTINE_VERSION}")
    files = {str(p): file_sha(package.locate_file(p)) for p in package.files or []
        if str(p).startswith("valentine/") and str(p).endswith(".py")}
    if not files:
        raise ValueError("Cannot fingerprint the installed Valentine package")
    versions = {name: metadata.version(name) for name in ("valentine", "pandas", "numpy", "scipy", "nltk",
        "networkx", "anytree", "chardet", "rapidfuzz", "PuLP", "POT", "python-dateutil", "regex")}
    return {"version": package.version, "python_sources_sha256": digest(files), "dependencies": versions}


def configure_offline_nltk(output):
    """Replace only resource acquisition, never linguistic computations or matching."""
    import nltk
    root = str((Path(output) / "nltk_data").resolve())
    nltk.data.path[:] = [root]

    def local_resource(resource, *args, **kwargs):
        nltk.data.path[:] = [root]
        if resource not in RESOURCES:
            raise ValueError("Unprepared NLTK resource requested during inference")
        nltk.data.find(f"{RESOURCES[resource][0]}/{resource}")
        return True

    # Valentine's fallback normally downloads into HOME, even with NLTK_DATA set.
    nltk.download = local_resource
