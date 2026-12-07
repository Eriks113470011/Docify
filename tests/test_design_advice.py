from copy import deepcopy

from fastapi.testclient import TestClient
import pytest

from docify.api import app
from docify.design_advice import DesignAdviceRequest, OPERATIONS, advise


def request():
    return {"weights": dict(zip(OPERATIONS, [20, 60, 5, 5, 5, 5])),
            "equivalent_operations_confirmed": True,
            "candidates": [{"layout": layout, "operation_ms": dict(zip(OPERATIONS, costs)),
                            "document_bytes": 8192, "maximum_children": 100, "evidence": "estimate"}
                           for layout, costs in [("references", [1, 5, 5, 5, 1, 1]),
                                                 ("embed-main", [1, 1, 5, 400, 1, 1]),
                                                 ("embed-related", [1, 3, 1, 5, 1, 1])]]}


def test_rare_expensive_operation_changes_preferred_layout_without_writes():
    data = request(); result = advise(DesignAdviceRequest.model_validate(data))
    assert result["preferred"] == ["embed-related"] and not result["writes_performed"]
    main = result["candidates"][1]
    assert main["contributions_ms"]["summary"] == 20.
    data["weights"]["summary"] = 0
    assert advise(DesignAdviceRequest.model_validate(data))["preferred"] == ["embed-main"]


@pytest.mark.parametrize("field", ["cost", "size", "children", "equivalence"])
def test_missing_evidence_never_produces_an_automatic_recommendation(field):
    data = request()
    if field == "cost": data["candidates"][0]["operation_ms"].pop("summary")
    elif field == "size": data["candidates"][1]["document_bytes"] = None
    elif field == "children": data["candidates"][2]["maximum_children"] = None
    else: data["equivalent_operations_confirmed"] = False
    result = advise(DesignAdviceRequest.model_validate(data))
    assert result["status"] == "needs_evidence" and result["preferred"] == []


def test_growth_constraints_can_exclude_an_embedding_and_equal_costs_stay_tied():
    data = request(); data["candidates"][2]["maximum_children"] = 10001
    result = advise(DesignAdviceRequest.model_validate(data))
    assert result["candidates"][2]["eligible"] is False
    assert result["preferred"] == ["references"]
    for candidate in data["candidates"]:
        candidate["operation_ms"] = {q: 1. for q in OPERATIONS}
    result = advise(DesignAdviceRequest.model_validate(data))
    assert result["preferred"] == ["references", "embed-main"]


@pytest.mark.parametrize("bad", [float("inf"), float("nan"), -1., True, "1"])
def test_invalid_costs_cannot_enter_the_advisor(bad):
    data = request(); data["candidates"][0]["operation_ms"]["lookup"] = bad
    with pytest.raises(ValueError): DesignAdviceRequest.model_validate(data)


def test_api_is_independent_of_mongodb_and_rejects_unknown_operations(monkeypatch):
    monkeypatch.setattr("pymongo.MongoClient", lambda *a, **k: pytest.fail("Advisor opened a database connection"))
    with TestClient(app, base_url="http://127.0.0.1") as client:
        assert client.post("/api/design-advice", json=request()).json()["preferred"] == ["embed-related"]
        data = request(); data["weights"]["unknown"] = 5
        assert client.post("/api/design-advice", json=data).status_code == 422
        data = request(); data["candidates"].append(deepcopy(data["candidates"][0]))
        assert client.post("/api/design-advice", json=data).status_code == 422


@pytest.mark.parametrize("constant", ["NaN", "Infinity", "-Infinity"])
def test_nonfinite_http_costs_return_validation_errors_not_server_errors(constant):
    import json
    data = request()
    raw = json.dumps(data).replace('"lookup": 1', '"lookup": ' + constant, 1)
    with TestClient(app, base_url="http://127.0.0.1", raise_server_exceptions=False) as client:
        response = client.post("/api/design-advice", content=raw, headers={"Content-Type": "application/json"})
        assert response.status_code == 422
        assert response.json()["detail"]
