"""Stored application models are raw JSON from whichever phase wrote them.

A run saved before Phase 7 has no race_evidence on its resources, and the
dashboard reading `resource.race_evidence.length` crashed the whole run page.
The API now fills schema defaults on read, so old runs keep rendering.
"""

from app.api.runs import _normalize_model


def _old_model() -> dict[str, object]:
    # Shape written before race_evidence existed.
    return {
        "title": "crAPI",
        "base_url": "http://localhost:8888",
        "resources": {
            "order": {
                "name": "order",
                "id_params": ["order_id"],
                "endpoint_keys": ["GET /workshop/api/shop/orders/{order_id}"],
                "ownership_evidence": ["views.py:122: order = Order.objects.get(id=order_id)"],
            }
        },
        "endpoints": [],
        "transitions": [],
    }


def test_old_model_gets_missing_fields_defaulted() -> None:
    model = _normalize_model(_old_model())
    assert model is not None
    order = model["resources"]["order"]
    assert order["race_evidence"] == []
    # Existing data is carried through untouched.
    assert order["ownership_evidence"] == ["views.py:122: order = Order.objects.get(id=order_id)"]


def test_unreadable_model_is_returned_as_is_not_an_error() -> None:
    broken = {"resources": "not a dict"}
    assert _normalize_model(broken) == broken


def test_missing_model_stays_none() -> None:
    assert _normalize_model(None) is None
