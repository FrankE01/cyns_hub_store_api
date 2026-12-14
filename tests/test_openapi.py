import json
from pathlib import Path
from typing import Any

from api.cli import export_openapi
from api.core.config import PROJECT_ROOT
from api.main import app


def _collect_refs(node: Any) -> list[str]:
    refs: list[str] = []
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "$ref" and isinstance(value, str):
                refs.append(value)
            else:
                refs.extend(_collect_refs(value))
    elif isinstance(node, list):
        for item in node:
            refs.extend(_collect_refs(item))
    return refs


def test_openapi_schema_has_expected_domains_and_valid_refs() -> None:
    """Verify app.openapi() covers all API domains and has no broken $ref pointers."""
    schema = app.openapi()

    assert schema["openapi"].startswith("3.")
    assert schema["info"]["title"] == "Cyn's Hub Store API"

    paths = set(schema["paths"].keys())
    expected_paths = {
        "/api/v1/",
        "/api/v1/auth/login",
        "/api/v1/categories",
        "/api/v1/products",
        "/api/v1/checkout/quote",
        "/api/v1/orders",
        "/api/v1/payments/initialize",
        "/api/v1/payments/webhook",
        "/api/v1/analytics/events",
        "/api/v1/admin/orders",
        "/api/v1/admin/notifications/logs",
    }
    missing = expected_paths - paths
    assert not missing, f"Missing expected OpenAPI paths: {sorted(missing)}"

    # Verify every internal JSON pointer ($ref) resolves inside the schema
    for ref in _collect_refs(schema):
        if ref.startswith("#/"):
            target: Any = schema
            for part in ref[2:].split("/"):
                assert part in target, f"Broken OpenAPI $ref: {ref}"
                target = target[part]


def test_exported_openapi_json_matches_live_schema() -> None:
    """Guard against drift between apps/api/openapi.json and app.openapi()."""
    openapi_path = PROJECT_ROOT / "openapi.json"
    assert openapi_path.is_file(), (
        "apps/api/openapi.json is missing; run `uv run export-openapi`."
    )
    exported = json.loads(openapi_path.read_text(encoding="utf-8"))
    assert exported == app.openapi(), (
        "apps/api/openapi.json is out of date; run `uv run export-openapi` to regenerate."
    )


def test_export_openapi_writes_to_custom_path(tmp_path: Path) -> None:
    """Verify export_openapi() writes valid formatted JSON to a specified path."""
    out = tmp_path / "nested" / "openapi.json"
    written = export_openapi(out)
    assert written == out
    assert out.is_file()
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data == app.openapi()
