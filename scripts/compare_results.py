import json
import argparse
from pathlib import Path
from collections import defaultdict

def load_json(file_path: Path):
    """Load JSON file, handling both list and dict structures.
    Returns a dict mapping a unique key to the record.
    """
    with file_path.open('r', encoding='utf-8') as f:
        data = json.load(f)
    # If top-level is a list, keep as is; if dict, try to get list under a key
    if isinstance(data, dict):
        # Try common keys
        for key in ['results', 'data', 'records']:
            if key in data and isinstance(data[key], list):
                data = data[key]
                break
        else:
            # If it's a dict of records keyed by id, keep as dict
            if all(isinstance(v, dict) for v in data.values()):
                return data
            # otherwise wrap single dict into list
            data = [data]
    # Now data should be a list of dicts
    records = {}
    for rec in data:
        if not isinstance(rec, dict):
            continue
        # Determine a unique identifier; try common fields
        uid = rec.get('attachment_url') or rec.get('file_name') or rec.get('invoice_number') or rec.get('id')
        if uid is None:
            # fallback to index
            uid = f"idx_{len(records)}"
        records[uid] = rec
    return records

def compare_records(ref: dict, test: dict):
    """Compare two record dictionaries.
    Returns summary dict with counts and detailed mismatches.
    """
    summary = {
        'total_ref': len(ref),
        'total_test': len(test),
        'matched': 0,
        'missing_in_test': [],
        'missing_in_ref': [],
        'field_mismatches': []
    }
    # Records present in both
    for uid, ref_rec in ref.items():
        test_rec = test.get(uid)
        if test_rec is None:
            summary['missing_in_test'].append(uid)
            continue
        # Compare fields
        mismatched_fields = []
        for key, ref_val in ref_rec.items():
            test_val = test_rec.get(key)
            if test_val != ref_val:
                mismatched_fields.append({
                    'field': key,
                    'ref': ref_val,
                    'test': test_val
                })
        if mismatched_fields:
            summary['field_mismatches'].append({
                'uid': uid,
                'differences': mismatched_fields
            })
        else:
            summary['matched'] += 1
    # Find records only in test
    for uid in test.keys():
        if uid not in ref:
            summary['missing_in_ref'].append(uid)
    return summary

def main():
    parser = argparse.ArgumentParser(description='Compare senior system JSON with test batch results')
    parser.add_argument('--senior', type=str, default='Recent_parsed_data_sample.json',
                        help='Path to senior system parsed JSON')
    parser.add_argument('--test', type=str, default='hotel_invoice_db.test_results_500.json',
                        help='Path to test batch JSON output')
    parser.add_argument('--output', type=str, default='comparison_report.json',
                        help='Path to write comparison summary')
    args = parser.parse_args()

    senior_path = Path(args.senior)
    test_path = Path(args.test)
    output_path = Path(args.output)

    if not senior_path.is_file():
        raise FileNotFoundError(f"Senior JSON file not found: {senior_path}")
    if not test_path.is_file():
        raise FileNotFoundError(f"Test JSON file not found: {test_path}")

    senior_records = load_json(senior_path)
    test_records = load_json(test_path)

    report = compare_records(senior_records, test_records)

    # Write report
    with output_path.open('w', encoding='utf-8') as f:
        json.dump(report, f, indent=2, ensure_ascii=False)

    # Also pretty‑print a short summary to stdout
    print('=== Comparison Summary ===')
    print(f"Senior records: {report['total_ref']}")
    print(f"Test records   : {report['total_test']}")
    print(f"Exact matches  : {report['matched']}")
    print(f"Missing in test: {len(report['missing_in_test'])}")
    print(f"Missing in senior: {len(report['missing_in_ref'])}")
    print(f"Field mismatches: {len(report['field_mismatches'])}")
    if report['field_mismatches']:
        print('\nSample field mismatch (first 3):')
        for diff in report['field_mismatches'][:3]:
            print(f"- UID: {diff['uid']}")
            for d in diff['differences']:
                print(f"    {d['field']}: senior={d['ref']} | test={d['test']}")

if __name__ == '__main__':
    main()
