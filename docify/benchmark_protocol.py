"""Data/group reservation and a frozen, single-release holdout workflow.

This is a procedural guard for the new runner, not access control over local data.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Literal

from pydantic import Field, StrictInt

from .benchmark_support import file_sha, read_json
from .evaluation import StrictModel
from .matching_model import digest
from .training import publish
from .wdc_data import load_wdc, identity, overlaps
from .wdc_experiments import load_benchmark_model, model_kind


class Group(StrictModel):
    source_group: str = Field(min_length=1, max_length=256)
    target_group: str = Field(min_length=1, max_length=256)
    domain: str = Field(min_length=1, max_length=128)


class GroupDeclarations(StrictModel):
    corpus_name: str = Field(min_length=1, max_length=128)
    source_provenance: str = Field(min_length=1, max_length=4096)
    labels_provenance: str = Field(min_length=1, max_length=4096)
    labels_status: Literal["pending-review", "published-reference", "independently-reviewed"]
    cases: dict[str, Group] = Field(min_length=3, max_length=250)


class Reference(StrictModel):
    manifest: str = Field(min_length=1, max_length=4096)
    manifest_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    archive_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class Inventory(StrictModel):
    kind: Literal["logistic", "gradient-boosting", "tfidf", "tfidf-rules", "tfidf-headers", "semantic", "semantic-rules"]
    path: str = Field(min_length=1, max_length=4096)
    definition_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    file_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    threshold: float = Field(ge=0, le=1, allow_inf_nan=False)


class Reservation(StrictModel):
    format: Literal["docify.benchmark-reservation"]
    format_version: StrictInt = Field(ge=1, le=1)
    created_at: str = Field(min_length=1, max_length=128)
    manifest: str = Field(min_length=1, max_length=4096)
    manifest_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    archive_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    groups_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    declarations: GroupDeclarations
    references: list[Reference] = Field(max_length=20)
    split_table_pairs: dict[str, StrictInt]
    notes: list[str] = Field(max_length=10)


class Protocol(StrictModel):
    format: Literal["docify.benchmark-protocol"]
    format_version: StrictInt = Field(ge=1, le=1)
    created_at: str = Field(min_length=1, max_length=128)
    reservation: str = Field(min_length=1, max_length=4096)
    reservation_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    models: list[Inventory] = Field(min_length=1, max_length=7)
    baseline: str = Field(pattern=r"^[a-z][a-z-]{0,40}$")
    primary_metric: Literal["explicit-labeled-pair micro-F1"]
    label_policy: Literal["Unlisted pairs remain unknown"]
    prediction_policy: Literal["Independent pair decisions with frozen artifact thresholds; no test-driven selection"]


def model_inventory(paths):
    if not 1 <= len(paths) <= 7:
        raise ValueError("Supply one to seven frozen benchmark models")
    models = [load_benchmark_model(Path(path)) for path in paths]
    inventory = [{"kind": model_kind(model), "path": str(Path(path).resolve()), "definition_sha256": model.sha256,
        "file_sha256": file_sha(path), "threshold": model.definition.threshold} for path, model in zip(paths, models)]
    if len({m["kind"] for m in inventory}) != len(inventory):
        raise ValueError("Compare at most one model of each kind")
    return models, inventory


def sealed(payload):
    return {"definition": payload, "sha256": digest(payload)}


def open_seal(path, kind):
    raw = read_json(path)
    if not isinstance(raw, dict) or set(raw) != {"definition", "sha256"} or not isinstance(raw["definition"], dict):
        raise ValueError("Invalid sealed benchmark document")
    d = raw["definition"]
    if raw["sha256"] != digest(d) or d.get("format") != kind or type(d.get("format_version")) is not int or d["format_version"] != 1:
        raise ValueError("Benchmark document checksum/format mismatch")
    schema = {"docify.benchmark-reservation": Reservation, "docify.benchmark-protocol": Protocol}.get(kind)
    if schema is None:
        raise ValueError("Unknown benchmark document format")
    schema.model_validate(d)
    return d, raw["sha256"]


def validate_groups(manifest, declarations):
    if set(declarations.cases) != {case.table_name for case in manifest.cases}:
        raise ValueError("Group declarations must cover exactly every table-pair ID")
    seen_groups, seen_bytes = {}, {}
    for case in manifest.cases:
        group = declarations.cases[case.table_name]
        for registry, values in ((seen_groups, (group.source_group, group.target_group)),
                                 (seen_bytes, (case.source.sha256, case.target.sha256))):
            for value in values:
                if value in registry and registry[value] != case.split:
                    raise ValueError("A declared source/target lineage or exact table bytes cross splits")
                registry[value] = case.split


def reserve_benchmark(manifest_path, *, groups_path, reference_manifests, output):
    if output.exists():
        raise ValueError("Choose a new reservation directory")
    manifest, manifest_sha, _ = load_wdc(manifest_path)
    groups_sha = file_sha(groups_path)
    declarations = GroupDeclarations.model_validate(read_json(groups_path))
    validate_groups(manifest, declarations)
    if len(reference_manifests) > 20:
        raise ValueError("Use at most twenty reference corpora")
    references = []
    for path in reference_manifests:
        ref, sha, _ = load_wdc(path)
        if overlaps(manifest.cases, [identity(c) for c in ref.cases]):
            raise ValueError("Reserved corpus overlaps a reference corpus's table bytes or pair IDs; use distinct source data and namespaced IDs")
        references.append({"manifest": str(Path(path).resolve()), "manifest_sha256": sha, "archive_sha256": ref.archive.sha256})
    definition = {"format": "docify.benchmark-reservation", "format_version": 1,
        "created_at": datetime.now(timezone.utc).isoformat(), "manifest": str(Path(manifest_path).resolve()),
        "manifest_sha256": manifest_sha, "archive_sha256": manifest.archive.sha256,
        "groups_sha256": groups_sha, "declarations": declarations.model_dump(), "references": references,
        "split_table_pairs": {split: sum(c.split == split for c in manifest.cases) for split in ("train", "development", "test")},
        "notes": ["No annotations parsed and no matcher scored by reservation. Group/label provenance is supplied by the researcher, not independently certified by this tool.",
            "Only the new benchmark workflow enforces this reservation. Other commands/manual reads can expose local data."]}
    if load_wdc(manifest_path)[1] != manifest_sha or file_sha(groups_path) != groups_sha:
        raise ValueError("Corpus/group declarations changed during reservation")
    for ref in references:
        if load_wdc(Path(ref["manifest"]))[1] != ref["manifest_sha256"]:
            raise ValueError("Reference corpus changed during reservation")
    publish(output, {"reservation.json": sealed(definition), "report.md": "# Reserved benchmark\n\nTest annotations were hashed, not parsed or scored. Review declared grouping and annotation provenance before freezing models.\n"})
    return definition


def verify_reservation(path):
    d, sha = open_seal(path, "docify.benchmark-reservation")
    declarations = GroupDeclarations.model_validate(d.get("declarations"))
    manifest, current_sha, _ = load_wdc(Path(d["manifest"]))
    if current_sha != d["manifest_sha256"] or manifest.archive.sha256 != d["archive_sha256"]:
        raise ValueError("Reserved corpus identity changed")
    validate_groups(manifest, declarations)
    counts = {split: sum(c.split == split for c in manifest.cases) for split in ("train", "development", "test")}
    if d["split_table_pairs"] != counts:
        raise ValueError("Reserved split counts differ from the corpus")
    for reference in d["references"]:
        ref, ref_sha, _ = load_wdc(Path(reference["manifest"]))
        if ref_sha != reference["manifest_sha256"] or ref.archive.sha256 != reference["archive_sha256"]:
            raise ValueError("Reference corpus identity changed")
        if overlaps(manifest.cases, [identity(c) for c in ref.cases]):
            raise ValueError("Reserved corpus overlaps a reference corpus")
    return d, sha, manifest


def freeze_benchmark(reservation_path, *, model_paths, baseline, output):
    if output.exists():
        raise ValueError("Choose a new frozen-protocol directory")
    d, sha, manifest = verify_reservation(reservation_path)
    if d["declarations"]["labels_status"] == "pending-review":
        raise ValueError("Document published or independently reviewed reference labels before freezing")
    if (Path(reservation_path).parent / "holdout-exposure.json").exists():
        raise ValueError("This holdout has already been released in this workflow")
    models, inventory = model_inventory(model_paths)
    if any(m.format == "docify.measurement-pair-matcher" for m in models):
        raise ValueError("Reserved external holdout protocols for measurement models are not supported yet")
    names = {i["kind"] for i in inventory} | {"exact", "name", "aliases", "hybrid"}
    if baseline not in names:
        raise ValueError("The predeclared baseline must be one compared method")
    ids = [i for model in models for i in model.definition.train + model.definition.development]
    if overlaps([c for c in manifest.cases if c.split == "test"], ids):
        raise ValueError("Reserved test overlaps model training/selection sources")
    definition = {"format": "docify.benchmark-protocol", "format_version": 1,
        "created_at": datetime.now(timezone.utc).isoformat(), "reservation": str(Path(reservation_path).resolve()),
        "reservation_sha256": sha, "models": inventory, "baseline": baseline,
        "primary_metric": "explicit-labeled-pair micro-F1", "label_policy": "Unlisted pairs remain unknown",
        "prediction_policy": "Independent pair decisions with frozen artifact thresholds; no test-driven selection"}
    publish(output, {"protocol.json": sealed(definition), "report.md": "# Frozen benchmark protocol\n\nModel identities, thresholds, label policy and the comparison baseline are fixed. Test labels were not parsed.\n"})
    return definition


def verify_release(protocol_path, manifest_path, inventory, baseline):
    d, sha = open_seal(protocol_path, "docify.benchmark-protocol")
    reservation, reservation_sha, _ = verify_reservation(Path(d["reservation"]))
    if d["reservation_sha256"] != reservation_sha or Path(reservation["manifest"]).resolve() != Path(manifest_path).resolve():
        raise ValueError("Holdout protocol does not describe this manifest/reservation")
    if d["models"] != inventory or d["baseline"] != baseline:
        raise ValueError("Models, artifacts, thresholds or baseline differ from the frozen protocol")
    exposure = Path(d["reservation"]).parent / "holdout-exposure.json"
    if exposure.exists():
        raise ValueError("Holdout already released; keep it as regression data and reserve a new final holdout")
    return {"protocol_sha256": sha, "reservation_sha256": reservation_sha, "exposure_path": str(exposure)}


def consume_release(release, output):
    # Exclusive create happens before any worker can parse test labels. Failures still count as exposure.
    path = Path(release["exposure_path"])
    try:
        with path.open("x", encoding="utf-8") as handle:
            json.dump({**release, "released_at": datetime.now(timezone.utc).isoformat(), "output": str(output.resolve()),
                "status": "exposure-recorded-before-scoring; success/failure is recorded in the output run-state.json"}, handle, indent=2)
            handle.write("\n")
    except FileExistsError as error:
        raise ValueError("Holdout was already released by another run") from error
