"""Every app route carries the contract's ``x-facility-scope`` (D138 (1a)) exactly when its
operation does in the bundled contract, so core's facilityId check, the scheduling service and
the contract agree on where the front desk may book."""

from __future__ import annotations

from typing import Any

import yaml  # type: ignore[import-untyped]

from app.modules.patients.tests.contract_routes import BUNDLE, METHODS, all_routes, make_app


def _contract_scopes() -> dict[str, str]:
    document: dict[str, Any] = yaml.safe_load(BUNDLE.read_text(encoding="utf-8"))
    return {op["operationId"]: op["x-facility-scope"]
            for item in document["paths"].values()
            for method in METHODS
            if (op := item.get(method)) is not None and "x-facility-scope" in op}


def test_the_routes_carry_the_contracts_facility_scope() -> None:
    routes = {route.operation_id: (route.openapi_extra or {}).get("x-facility-scope")
              for _, route in all_routes(make_app()) if route.operation_id}
    scopes = _contract_scopes()
    assert scopes, "the contract marks the booking operations (scheduling.yaml)"
    assert {op: routes.get(op) for op in scopes} == scopes
    assert {op for op, scope in routes.items() if scope} == set(scopes)
