import json
import os
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)
if SCRIPTS_DIR not in sys.path:
    sys.path.append(SCRIPTS_DIR)

from typing import Optional


def main(output_path: Optional[str] = None) -> int:
    """Compile and atomically write the validated complaint dataset."""
    try:
        try:
            from scripts.compile_database import compile_database
        except ImportError:
            from compile_database import compile_database

        compiled = compile_database(output_path=output_path)
    except (FileNotFoundError, IsADirectoryError, OSError, ValueError, TypeError) as exc:
        print(f"[ERROR] Failed to compile full database: {exc}", file=sys.stderr)
        return 1

    category_counts: dict[str, int] = {}
    for rec in compiled:
        cat = str(rec.get("category") or "unknown")
        category_counts[cat] = category_counts.get(cat, 0) + 1

    print("================ DATASET COMPILATION SUMMARY ================")
    print(f"Total Records: {len(compiled)}")
    print("\n--- Category Distribution ---")
    for cat, c in sorted(category_counts.items()):
        print(f"  {cat:20s}: {c:3d} records")
    print(f"\nSuccessfully compiled and wrote {len(compiled)} records to {compiled.file_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
