#!/usr/bin/env python3
"""
Download PV data from an EPICS Archiver Appliance in JSON format.
Uses only the Python Standard Library with strict ISO 8601 validation
and streaming gzip/deflate decompression.
"""

import argparse
from datetime import datetime, timedelta, timezone
import gzip
import re
import shutil
import sys
import urllib.error
import urllib.parse
import urllib.request
import zlib

DEFAULT_BASE_URL = "https://archiver.bessy.de/BESSY/retrieval/data"
ENDPOINT = "getData.json"
CHUNK_SIZE = 64 * 1024  # 64 KB chunks for memory-efficient streaming

# Strict ISO 8601 Regex enforcing:
# - YYYY-MM-DD with dashes
# - Literal 'T' separator
# - HH:MM:SS with colons (and optional .microseconds)
# - Optional timezone: 'Z', '+HH', '-HH', '+HH:MM', '-HH:MM', '+HHMM', '-HHMM'
ISO8601_REGEX = re.compile(
    r"^(?P<datetime>\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})"
    r"(?P<fraction>\.\d+)?"
    r"(?P<tz>Z|[+-]\d{2}(?::?\d{2})?)?$"
)


def validate_iso8601_date(date_str: str, param_name: str) -> tuple[str, datetime]:
    """
    Validate that date_str strictly follows ISO 8601 format:
    YYYY-MM-DDTHH:MM:SS[.sss][Z|+HH[:MM]|-HH[:MM]]
    Returns (normalized_date_str, parsed_datetime_obj).
    Aborts the program with an error message if invalid.
    """
    # Normalize any pre-encoded '%2B' back to '+' before validating
    normalized = urllib.parse.unquote(date_str.strip())

    match = ISO8601_REGEX.match(normalized)
    if not match:
        print(
            f"Error: Invalid ISO 8601 date format for {param_name}: '{date_str}'\n"
            "Expected format: YYYY-MM-DDTHH:MM:SS[+HH[:MM]|Z] "
            "(with dashes in date, 'T' separator, and colons in time,\n"
            "e.g., '2019-01-31T08:00:00+02' or '2019-01-31T08:00:00Z').",
            file=sys.stderr
        )
        sys.exit(1)

    dt_part = match.group("datetime")
    frac_part = match.group("fraction") or ""
    tz_part = match.group("tz")

    # Validate calendar correctness (e.g. reject 2019-02-30 or hour 25)
    try:
        dt = datetime.strptime(dt_part, "%Y-%m-%dT%H:%M:%S")
        if frac_part:
            # Pad or truncate fraction to 6 digits (microseconds)
            micros = int(frac_part[1:].ljust(6, "0")[:6])
            dt = dt.replace(microsecond=micros)
    except ValueError as e:
        print(
            f"Error: Invalid calendar date or time for {param_name} ('{date_str}'): {e}",
            file=sys.stderr
        )
        sys.exit(1)

    # Parse and validate timezone offset if provided
    if tz_part:
        if tz_part == "Z":
            dt = dt.replace(tzinfo=timezone.utc)
        else:
            sign = 1 if tz_part[0] == "+" else -1
            tz_digits = tz_part[1:].replace(":", "")
            tz_hours = int(tz_digits[:2])
            tz_minutes = int(tz_digits[2:4]) if len(tz_digits) == 4 else 0

            if tz_hours > 23 or tz_minutes > 59:
                print(
                    f"Error: Invalid timezone offset '{tz_part}' in {param_name} ('{date_str}').",
                    file=sys.stderr
                )
                sys.exit(1)

            offset = timedelta(hours=tz_hours, minutes=tz_minutes) * sign
            dt = dt.replace(tzinfo=timezone(offset))

    return normalized, dt


def parse_arguments():
    parser = argparse.ArgumentParser(
        description="Download PV data from an EPICS Archiver Appliance in JSON format."
    )
    parser.add_argument(
        "-f", "--file",
        required=True,
        help="Specify output FILE (required)"
    )
    parser.add_argument(
        "-b", "--base-url",
        default=DEFAULT_BASE_URL,
        help=f"Specify archiver base URL (default: {DEFAULT_BASE_URL})"
    )
    parser.add_argument(
        "-s", "--from",
        dest="from_date",
        help="Start date in ISO 8601 format (e.g. 2019-01-31T08:00:00+02)"
    )
    parser.add_argument(
        "-e", "--to",
        dest="to_date",
        help="End date in ISO 8601 format (e.g. 2019-01-31T08:01:00+02)"
    )
    parser.add_argument(
        "-r", "--range",
        dest="date_range",
        help="Specify date range as comma-separated pair: FROM,TO"
    )
    parser.add_argument(
        "-v", "--verbose",
        action="store_true",
        help="Show what the script does"
    )
    parser.add_argument(
        "-n", "--dry-run", "--dry_run",
        dest="dry_run",
        action="store_true",
        help="Just show what the script would do"
    )
    parser.add_argument(
        "pvs",
        metavar="PV",
        nargs="+",
        help="One or more EPICS Process Variable names"
    )

    args = parser.parse_args()

    # Handle --range option if provided
    if args.date_range:
        parts = args.date_range.split(",", 1)
        if len(parts) != 2 or not parts[0].strip() or not parts[1].strip():
            parser.error("Invalid --range format. Expected 'FROM,TO'.")
        args.from_date, args.to_date = parts[0].strip(), parts[1].strip()

    # Validate that both from_date and to_date are present
    if not args.from_date or not args.to_date:
        parser.error(
            "You must specify both start and end dates "
            "(using --from and --to, or --range)."
        )

    # Perform strict ISO 8601 syntactic and calendar validation
    args.from_date, from_dt = validate_iso8601_date(args.from_date, "--from")
    args.to_date, to_dt = validate_iso8601_date(args.to_date, "--to")

    # Chronological sanity check if both dates have timezone info (or both lack it)
    if (from_dt.tzinfo is None) == (to_dt.tzinfo is None):
        if from_dt > to_dt:
            print(
                f"Error: Start date ({args.from_date}) cannot be after end date ({args.to_date}).",
                file=sys.stderr
            )
            sys.exit(1)

    return args


def encode_param(value: str) -> str:
    """
    Safely URL-encode parameter values.
    1. Unquotes first so pre-encoded strings (like '%2B02') aren't double-encoded.
    2. Encodes special characters (like '+' -> '%2B') while keeping ':', '(', ')',
       '[', and ']' readable for EPICS PV names and ISO 8601 timestamps.
    """
    normalized = urllib.parse.unquote(value)
    return urllib.parse.quote(normalized, safe=":()[]")


def build_url(base_url: str, endpoint: str, pvs: list, from_date: str, to_date: str) -> str:
    """Construct the full EPICS Archiver retrieval URL."""
    clean_base = base_url.rstrip("/")

    query_parts = []
    for pv in pvs:
        query_parts.append(f"pv={encode_param(pv)}")

    query_parts.append(f"from={encode_param(from_date)}")
    query_parts.append(f"to={encode_param(to_date)}")

    query_string = "&".join(query_parts)
    return f"{clean_base}/{endpoint}?{query_string}"


def download_stream(url: str, output_file: str, verbose: bool = False):
    """
    Download data from URL using HTTP compression (gzip/deflate)
    and stream it directly to output_file without loading the whole file into RAM.
    """
    headers = {
        "Accept-Encoding": "gzip, deflate",
        "Accept": "application/json",
        "User-Agent": "EPICS-Archiver-Python-Client/1.0"
    }

    req = urllib.request.Request(url, headers=headers, method="GET")

    try:
        with urllib.request.urlopen(req) as response:
            content_encoding = response.info().get("Content-Encoding", "").lower()

            if verbose:
                print(f"HTTP Status      : {response.status} {response.reason}")
                print(f"Content-Type     : {response.info().get('Content-Type', 'unknown')}")
                print(f"Content-Encoding : {content_encoding or 'none (uncompressed)'}")

            # Wrap the response stream in the appropriate decompressor on the fly
            if "gzip" in content_encoding:
                stream = gzip.GzipFile(fileobj=response, mode="rb")
            elif "deflate" in content_encoding:
                stream = DeflateStream(response)
            else:
                stream = response

            with open(output_file, "wb") as out_fp:
                shutil.copyfileobj(stream, out_fp, length=CHUNK_SIZE)

    except urllib.error.HTTPError as e:
        print(f"Error: HTTP {e.code} - {e.reason} for URL: {url}", file=sys.stderr)
        sys.exit(1)
    except urllib.error.URLError as e:
        print(f"Error: Failed to reach server - {e.reason}", file=sys.stderr)
        sys.exit(1)
    except OSError as e:
        print(f"Error: File or I/O failure - {e}", file=sys.stderr)
        sys.exit(1)


class DeflateStream:
    """Minimal file-like wrapper to stream-decompress 'deflate' HTTP responses."""
    def __init__(self, fp):
        self.fp = fp
        # wbits = 32 + 15 automatically detects zlib header or gzip header
        self.decompressor = zlib.decompressobj(32 + zlib.MAX_WBITS)
        self.eof = False

    def read(self, size=-1):
        if self.eof:
            return b""
        while True:
            chunk = self.fp.read(CHUNK_SIZE if size < 0 else size)
            if not chunk:
                self.eof = True
                return self.decompressor.flush()
            data = self.decompressor.decompress(chunk)
            if data:
                return data


def main():
    args = parse_arguments()

    full_url = build_url(
        base_url=args.base_url,
        endpoint=ENDPOINT,
        pvs=args.pvs,
        from_date=args.from_date,
        to_date=args.to_date
    )

    if args.verbose or args.dry_run:
        print(f"Base URL         : {args.base_url.rstrip('/')}")
        print(f"PVs ({len(args.pvs)})          : {' '.join(args.pvs)}")
        print(f"From Date        : {args.from_date}")
        print(f"To Date          : {args.to_date}")
        print(f"Full URL         : {full_url}")
        print(f"Output File      : {args.file}")

    if args.dry_run:
        print("Dry run enabled. Exiting without downloading.")
        sys.exit(0)

    download_stream(full_url, args.file, verbose=args.verbose)

    if args.verbose:
        print(f"Success: Archiver data downloaded and saved to '{args.file}'.")


if __name__ == "__main__":
    main()
