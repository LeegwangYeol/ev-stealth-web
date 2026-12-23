#!/usr/bin/env python3
"""
Master Complaint Database Compiler for Global EV Critical Defect & Comparative Research.
Assembles, validates, and serializes the complete 264-case multi-brand complaint dataset.
"""

import errno
import json
import os
import sys
from typing import Any, Dict, List, Optional, Union

# Add root directory to path (and append scripts/ so scripts/run_*.py never shadow root entrypoints)
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)
if _SCRIPTS_DIR not in sys.path:
    sys.path.append(_SCRIPTS_DIR)

from scrapers.common_utils import ComplaintRecord
from tracker.atomic_writer import FileLock, atomic_write_json, get_lock_path
from part1_tesla_hyundai import tesla_records, hyundai_records
from part2_kia_genesis_mercedes import kia_records, genesis_records, mercedes_records
from part3_bmw_porsche_polestar_gm import bmw_records, porsche_records, polestar_records, gm_records
from part4_chinese_ev import chinese_records


class CompiledDatabaseResult(list):
    """List of compiled complaint records that also evaluates to the output file path as string."""

    def __init__(self, records: List[Dict[str, Any]], file_path: str):
        super().__init__(records)
        self.file_path = str(file_path)

    def __str__(self) -> str:
        return self.file_path

    def __repr__(self) -> str:
        return f"<CompiledDatabaseResult file_path={self.file_path!r} records={len(self)}>"

    def __fspath__(self) -> str:
        return self.file_path


def compile_database(
    output_path: Optional[str] = None,
    slang_path: Optional[str] = None,
    write_output: bool = True,
) -> CompiledDatabaseResult:
    all_raw_groups = [
        ("Tesla", tesla_records),
        ("Hyundai", hyundai_records),
        ("Kia", kia_records),
        ("Genesis", genesis_records),
        ("Mercedes-Benz EQ", mercedes_records),
        ("BMW i Series", bmw_records),
        ("Porsche Taycan", porsche_records),
        ("Polestar", polestar_records),
        ("Chevrolet / GM", gm_records),
        ("BYD & Chinese EVs", chinese_records),
    ]

    all_records = []
    seen_ids = set()
    seen_quotes = set()

    for brand_name, records in all_raw_groups:
        for r in records:
            rec_id = r[0]
            if rec_id in seen_ids:
                raise ValueError(f"Duplicate record ID found: {rec_id}")
            seen_ids.add(rec_id)

            quote = r[8]
            quote_prefix = quote[:40].strip()
            if quote_prefix in seen_quotes:
                raise ValueError(f"Duplicate quote prefix found in {rec_id}: {quote_prefix}")
            seen_quotes.add(quote_prefix)

            meta = {
                "author_type": r[11],
                "author_badge": r[12],
                "post_date": r[13],
                "view_count": r[14],
                "comment_count": r[15],
                "vote_count": r[16]
            }

            record = ComplaintRecord(
                id=rec_id,
                platform=r[1],
                board_name=r[2],
                post_url=r[3],
                post_title=r[4],
                target_vehicle=r[5],
                category=r[6],
                defect_topic=r[7],
                raw_quote=quote,
                slang_terms=r[9],
                severity=r[10],
                platform_metadata=meta,
                collected_at=f"{r[13]}T12:00:00Z"
            )
            ok, errs = record.validate()
            if not ok:
                raise ValueError(f"Invalid complaint record {rec_id}: {'; '.join(errs)}")
            all_records.append(record.to_dict())

    if output_path and str(output_path).strip():
        raw_out = str(output_path).strip()
        if "\x00" in raw_out:
            raise ValueError("output_path cannot contain null bytes")
        output_file = os.path.abspath(raw_out)
        if os.path.isdir(output_file) or raw_out.endswith(("/", "\\")):
            output_file = os.path.join(output_file, "compiled_complaints.json")
        if write_output:
            os.makedirs(os.path.dirname(output_file), exist_ok=True)
    else:
        output_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
        if write_output:
            os.makedirs(output_dir, exist_ok=True)
        output_file = os.path.join(output_dir, "compiled_complaints.json")

    if write_output:
        if os.path.islink(output_file):
            raise OSError(errno.ELOOP, f"Refusing to follow symlink target path: {output_file}")
        with FileLock(get_lock_path(output_file), timeout=15.0, fail_on_timeout=False) as lock:
            if not getattr(lock, "acquired", True):
                raise TimeoutError(f"Failed to acquire lock on {output_file}")
            atomic_write_json(
                all_records,
                output_file,
                indent=2,
                ensure_ascii=False,
                mode=0o644,
                temp_prefix=".tmp_compile_",
            )
        print(f"Successfully compiled {len(all_records)} complaint records to {output_file}")
    return CompiledDatabaseResult(all_records, output_file)

if __name__ == "__main__":
    compile_database()
