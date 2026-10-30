"""A reproducible regression benchmark, not evidence of general mapping accuracy."""
import json
import time
import tracemalloc
from pathlib import Path

from docify.inference import normalize, profile_dataset, suggest_mappings
from docify.models import TargetSchema
from docify.parsers import parse_file

root = Path(__file__).resolve().parents[1]
fixture = json.loads((root / "examples" / "evaluation.json").read_text())
schema = TargetSchema.model_validate_json((root / "examples" / "student-schema.json").read_text())
names = {field.name for field in schema.fields}
correct = baseline_correct = inferred_correct = manual = total_values = 0
tracemalloc.start()
start = time.perf_counter()
details = []
for index, case in enumerate(fixture["rows"]):
    dataset = parse_file("evaluation.json", json.dumps([{case["header"]: value} for value in case["values"]]).encode(), f"eval_{index}")
    profile = profile_dataset(dataset)
    suggestion = suggest_mappings([profile], schema)[0]
    baseline = normalize(case["header"]) if normalize(case["header"]) in names else None
    correct += suggestion["target"] == case["expected_mapping"]
    baseline_correct += baseline == case["expected_mapping"]
    inferred_correct += profile["fields"][0]["inferred_type"] == case["expected_type"]
    manual += suggestion["review_required"]
    total_values += len(case["values"])
    details.append({"header": case["header"], "expected": case["expected_mapping"], "hybrid": suggestion["target"], "exact_name": baseline})
elapsed = time.perf_counter() - start
_, peak = tracemalloc.get_traced_memory()
tracemalloc.stop()
count = len(fixture["rows"])
print(json.dumps({"scope": fixture["description"], "labeled_fields": count,
                  "hybrid_mapping_accuracy": correct / count, "exact_name_accuracy": baseline_correct / count,
                  "type_inference_accuracy": inferred_correct / count, "fields_requiring_review": manual,
                  "values_per_second": round(total_values / elapsed), "peak_traced_python_bytes": peak,
                  "elapsed_seconds": round(elapsed, 4), "details": details}, indent=2))
