#!/usr/bin/env python3
"""
Detailed comparison between two JSON outputs:
  * senior system (ground‑truth) – Recent_parsed_data_sample.json
  * test batch – hotel_invoice_db.test_results_500.json

The script reports:
  - Record‑level exact matches
  - Global field‑level accuracy
  - Per‑field accuracy (including an optional “important fields” view)
  - Missing / extra records
  - Full JSON report written to --output (default: comparison_report_detailed.json)
"""

import argparse
import json
from collections import defaultdict
from pathlib import Path

# ---------------------------------------------------------------------------
# Helper – load a JSON file and return a dict keyed by a stable identifier
# ---------------------------------------------------------------------------
def load_json(file_path: Path):
    """Return a dict {uid: record_dict}.
    Handles both list‑of‑dicts and dict‑of‑records structures.
    """
    with file_path.open("r", encoding="utf-8") as f:
        data = json.load(f)

    # Normalise top‑level container
    if isinstance(data, dict):
        # Look for a list under a common wrapper key
        for wrapper in ("results", "data", "records"):
            if wrapper in data and isinstance(data[wrapper], list):
                data = data[wrapper]
                break
        else:
            # If the dict itself maps ids → records, keep it
            if all(isinstance(v, dict) for v in data.values()):
                return data
            # Otherwise treat the dict as a single record
            data = [data]

    # At this point `data` is a list of dicts
    records = {}
    for rec in data:
        if not isinstance(rec, dict):
            continue
        # Choose a stable key – try the most common identifiers first
        uid = (
            rec.get("attachment_url")
            or rec.get("file_name")
            or rec.get("invoice_number")
            or rec.get("id")
        )
        if uid is None:
            uid = f"idx_{len(records)}"
        records[uid] = rec
    return records

# ---------------------------------------------------------------------------
# Core comparison logic – returns a rich dictionary of metrics
# ---------------------------------------------------------------------------
def compare(ref: dict, test: dict, important_fields: set | None = None):
    """Compare two record dictionaries.
    Returns a dict with summary statistics and per‑field breakdowns.
    """
    summary = {
        "total_ref_records": len(ref),
        "total_test_records": len(test),
        "exact_record_matches": 0,
        "missing_in_test": [],   # uid present only in ref
        "missing_in_ref": [],    # uid present only in test
        "field_mismatches": [],  # per‑record diff details (same as before)
        "global": {
            "total_fields_compared": 0,
            "total_matching_fields": 0,
            "accuracy": 0.0,
        },
        "per_field": {},   # field -> {total, matches, accuracy}
        "important": {},   # same shape but only for whitelist
    }

    # -------------------------------------------------------------------
    # Walk through every reference record
    # -------------------------------------------------------------------
    for uid, ref_rec in ref.items():
        test_rec = test.get(uid)
        if test_rec is None:
            summary["missing_in_test"].append(uid)
            continue

        # Record‑level exact match?
        if ref_rec == test_rec:
            summary["exact_record_matches"] += 1
            # Count all fields as matching for the global stats
            summary["global"]["total_fields_compared"] += len(ref_rec)
            summary["global"]["total_matching_fields"] += len(ref_rec)
            for field, _ in ref_rec.items():
                sf = summary["per_field"].setdefault(field, {"total": 0, "matches": 0})
                sf["total"] += 1
                sf["matches"] += 1
                if important_fields and field in important_fields:
                    imp = summary["important"].setdefault(field, {"total": 0, "matches": 0})
                    imp["total"] += 1
                    imp["matches"] += 1
            continue

        # -----------------------------------------------------------------
        # Field‑by‑field comparison for non‑exact records
        # -----------------------------------------------------------------
        mismatched_fields = []
        all_keys = set(ref_rec) | set(test_rec)
        for key in all_keys:
            ref_val = ref_rec.get(key)
            test_val = test_rec.get(key)

            # Global counters
            summary["global"]["total_fields_compared"] += 1
            if ref_val == test_val:
                summary["global"]["total_matching_fields"] += 1

            # Per‑field counters
            sf = summary["per_field"].setdefault(key, {"total": 0, "matches": 0})
            sf["total"] += 1
            if ref_val == test_val:
                sf["matches"] += 1

            if important_fields and key in important_fields:
                imp = summary["important"].setdefault(key, {"total": 0, "matches": 0})
                imp["total"] += 1
                if ref_val == test_val:
                    imp["matches"] += 1

            if ref_val != test_val:
                mismatched_fields.append({"field": key, "senior": ref_val, "test": test_val})

        if mismatched_fields:
            summary["field_mismatches"].append({"uid": uid, "differences": mismatched_fields})

    # -------------------------------------------------------------------
    # Find records that exist only in the test set
    # -------------------------------------------------------------------
    for uid in test:
        if uid not in ref:
            summary["missing_in_ref"].append(uid)

    # -------------------------------------------------------------------
    # Compute accuracies
    # -------------------------------------------------------------------
    g = summary["global"]
    g["accuracy"] = (
        g["total_matching_fields"] / g["total_fields_compared"]
        if g["total_fields_compared"] else 0.0
    )
    for field, stats in summary["per_field"].items():
        stats["accuracy"] = (stats["matches"] / stats["total"] if stats["total"] else 0.0)
    for field, stats in summary["important"].items():
        stats["accuracy"] = (stats["matches"] / stats["total"] if stats["total"] else 0.0)

    return summary

# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(
        description="Detailed JSON‑to‑JSON comparison (field‑level accuracy)."
    )
    parser.add_argument(
        "--senior",
        type=str,
        default="Recent_parsed_data_sample.json",
        help="Path to senior (ground‑truth) JSON file.",
    )
    parser.add_argument(
        "--test",
        type=str,
        default="hotel_invoice_db.test_results_500.json",
        help="Path to test batch JSON file.",
    )
    parser.add_argument(
        "--output",
        type=str,
        default="comparison_report_detailed.json",
        help="Where to write the full JSON report.",
    )
    parser.add_argument(
        "--important",
        type=str,
        default="most_important.txt",
        help="File with newline‑separated list of important fields (optional).",
    )
    args = parser.parse_args()

    senior_path = Path(args.senior)
    test_path = Path(args.test)
    output_path = Path(args.output)

    senior_records = load_json(senior_path)
    test_records = load_json(test_path)

    # Load optional whitelist of important fields
    important_set = None
    important_file = Path(args.important)
    if important_file.is_file():
        important_set = {line.strip() for line in important_file.read_text(encoding="utf-8").splitlines() if line.strip()}

    report = compare(senior_records, test_records, important_fields=important_set)

    # Write full JSON report
    with output_path.open("w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, ensure_ascii=False)

    # Human‑readable concise summary (stdout)
    print("\n=== Comparison Summary ===")
    print(f"Senior records          : {report['total_ref_records']}")
    print(f"Test records            : {report['total_test_records']}")
    print(f"Exact record matches    : {report['exact_record_matches']}")
    print(f"Missing in test         : {len(report['missing_in_test'])}")
    print(f"Missing in senior       : {len(report['missing_in_ref'])}")
    print(f"Global field accuracy   : {report['global']['accuracy']:.2%}")
    print(f"Total fields compared   : {report['global']['total_fields_compared']}")
    print(f"Matching fields         : {report['global']['total_matching_fields']}")

    # Show worst‑performing fields (top 3)
    per_field = report['per_field']
    worst = sorted(per_field.items(), key=lambda kv: kv[1]['accuracy'])[:3]
    if worst:
        print("\nFields with lowest accuracy:")
        for fld, stats in worst:
            print(f"  {fld:<30} → {stats['accuracy']:.2%} ({stats['matches']}/{stats['total']})")

    if important_set:
        print("\nImportant‑fields accuracy:")
        for fld, stats in report['important'].items():
            print(f"  {fld:<30} → {stats['accuracy']:.2%} ({stats['matches']}/{stats['total']})")

    if report['field_mismatches']:
        print("\nSample field mismatches (first 2 records):")
        for diff in report['field_mismatches'][:2]:
            print(f"- UID: {diff['uid']}")
            for d in diff['differences'][:3]:
                print(f"    {d['field']}: senior={d['senior']} | test={d['test']}")

if __name__ == "__main__":
    main()
