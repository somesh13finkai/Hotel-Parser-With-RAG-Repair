import argparse
import csv
import json
import sys
from pathlib import Path


def iter_json_objects(file_path: Path):
    """Yield JSON objects from a large, pretty‑printed JSON array.
    The file may be:
    1. NDJSON – one JSON object per line.
    2. A single JSON array where each object spans multiple lines (the current format).
    This implementation tracks brace depth to detect complete objects without loading the whole file.
    """
    with file_path.open('r', encoding='utf-8') as f:
        first_char = f.read(1)
        if not first_char:
            return  # empty file
        # If the file starts with '[' treat it as a JSON array
        if first_char == '[':
            buffer = ''
            depth = 0
            in_object = False
            for line in f:
                stripped = line.strip()
                # Skip the closing bracket of the array
                if stripped == ']' or stripped == '],':
                    break
                # Remove trailing commas that separate objects
                if stripped.endswith(',') and not in_object:
                    stripped = stripped[:-1]
                # Count braces to know when an object starts/ends
                open_braces = stripped.count('{')
                close_braces = stripped.count('}')
                if open_braces > 0:
                    in_object = True
                if in_object:
                    buffer += stripped + '\n'
                    depth += open_braces - close_braces
                    if depth == 0:
                        # End of a complete object
                        try:
                            obj = json.loads(buffer)
                            yield obj
                        except json.JSONDecodeError as e:
                            print(f"Failed to parse object: {e}", file=sys.stderr)
                        buffer = ''
                        in_object = False
        else:
            # Assume NDJSON – each line is a complete JSON object
            f.seek(0)
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    yield json.loads(line)
                except json.JSONDecodeError as e:
                    print(f"Skipping malformed line: {e}", file=sys.stderr)
                    continue


def extract_links(input_path: Path, output_path: Path):
    with output_path.open('w', newline='', encoding='utf-8') as csvfile:
        writer = csv.writer(csvfile)
        writer.writerow(['attachment_url', 'asset_link'])
        for rec in iter_json_objects(input_path):
            # The senior JSON stores URLs in a list under "attachment_url"
            attachment = rec.get('attachment_url')
            if isinstance(attachment, list):
                attachment = attachment[0] if attachment else None
            asset = rec.get('asset_link', '')
            if attachment:
                writer.writerow([attachment, asset])


def main():
    parser = argparse.ArgumentParser(
        description='Extract invoice links from a large JSON file and write a CSV compatible with run_test_batch.py')
    parser.add_argument('--input', type=str, default='HOTEL_PARSER_FAILED_CASES.json',
                        help='Path to the failed cases JSON file')
    parser.add_argument('--output', type=str, default='failed_invoice_links.csv',
                        help='Path to the output CSV file')
    args = parser.parse_args()

    input_path = Path(args.input)
    output_path = Path(args.output)
    extract_links(input_path, output_path)
    print(f'Extracted links written to {output_path}')

if __name__ == '__main__':
    main()
