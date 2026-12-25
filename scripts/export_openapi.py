"""Headless CLI exporting the deterministic FastAPI OpenAPI 3.1 schema for Stage 2 frontend codegen."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

DEFAULT_OPENAPI_PATH = REPO_ROOT / "docs" / "openapi.json"


def build_openapi_schema() -> dict[str, Any]:
    """Generate the FastAPI OpenAPI schema offline without touching any DB, .env, or frontend dist."""
    from src.api.app import create_app

    api = create_app(frontend_dist_dir=None, enable_docs=True)
    return api.openapi()


def serialize_openapi_schema() -> str:
    """Serialize the OpenAPI schema as deterministic, pretty-printed UTF-8 JSON."""
    schema = build_openapi_schema()
    return json.dumps(schema, indent=2, sort_keys=True) + "\n"


def export_openapi(
    output_path: Path = DEFAULT_OPENAPI_PATH,
    *,
    check: bool = False,
) -> int:
    """Write the OpenAPI contract to ``output_path`` or verify zero drift when ``check=True``."""
    expected = serialize_openapi_schema()

    if check:
        if not output_path.is_file():
            print(
                f"OpenAPI contract missing: {output_path}. "
                "Run `uv run python scripts/export_openapi.py` to generate it.",
                file=sys.stderr,
            )
            return 1

        actual = output_path.read_text(encoding="utf-8")
        if actual != expected:
            print(
                f"OpenAPI contract drift detected in {output_path}. "
                "Run `uv run python scripts/export_openapi.py` to refresh it.",
                file=sys.stderr,
            )
            return 1

        print(f"OpenAPI contract OK: {output_path} matches current FastAPI schema.")
        return 0

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(expected)

    path_count = len(json.loads(expected).get("paths", {}))
    print(f"Exported OpenAPI contract ({path_count} paths) to {output_path}.")
    return 0


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for exporting or verifying the FastAPI OpenAPI schema."""
    parser = argparse.ArgumentParser(
        description="Export or verify the deterministic Dad Fishing PWA FastAPI OpenAPI schema.",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=DEFAULT_OPENAPI_PATH,
        help=f"Destination JSON file path (default: {DEFAULT_OPENAPI_PATH}).",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Verify that the existing schema file matches the live FastAPI app without modifying it.",
    )
    args = parser.parse_args(argv)
    return export_openapi(args.output, check=args.check)


if __name__ == "__main__":
    raise SystemExit(main())
