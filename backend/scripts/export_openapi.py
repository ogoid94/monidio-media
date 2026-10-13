"""Export FastAPI OpenAPI JSON specification."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

# Ensure backend root is on sys.path
backend_dir = Path(__file__).resolve().parent.parent
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

from app.main import app  # noqa: E402


def export_openapi(output_path: Path | None = None) -> dict[str, Any]:
    """Generate OpenAPI specification dictionary and optionally save to file."""
    schema: dict[str, Any] = app.openapi()
    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(schema, f, indent=2, sort_keys=True)
            f.write("\n")
    return schema


def main() -> None:
    default_out = (
        Path(__file__).resolve().parent.parent.parent / "frontend" / "openapi.json"
    )
    parser = argparse.ArgumentParser(
        description="Export FastAPI OpenAPI JSON specification."
    )
    parser.add_argument(
        "--output",
        "-o",
        type=Path,
        default=default_out,
        help=f"Target output path (default: {default_out})",
    )
    args = parser.parse_args()
    export_openapi(args.output)
    print(f"Exported OpenAPI schema to {args.output}")


if __name__ == "__main__":
    main()
