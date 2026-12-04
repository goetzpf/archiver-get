#!/usr/bin/env python3

# Copyright 2026 Helmholtz-Zentrum Berlin für Materialien und Energie GmbH
# <https://www.helmholtz-berlin.de>
#
# Author: Goetz Pfeiffer <goetzpf@googlemail.com>
#
# This program is free software: you can redistribute it and/or modify it under
# the terms of the GNU General Public License as published by the Free Software
# Foundation, either version 3 of the License, or (at your option) any later
# version.
#
# This program is distributed in the hope that it will be useful, but WITHOUT
# ANY WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS
# FOR A PARTICULAR PURPOSE.  See the GNU General Public License for more
# details.
#
# You should have received a copy of the GNU General Public License along with
# this program.  If not, see <http://www.gnu.org/licenses/>.

"""
Download PV data from an EPICS Archiver Appliance in camonitor (default),
human-readable table, CSV, or raw JSON format.
Uses only the Python Standard Library with strict ISO 8601 validation
and streaming gzip decompression.
Without --base-url, archiver URLs are read from $HOME/.archiver-get.json.
"""

# pylint: disable= too-many-lines
# pylint: disable= invalid-name

import argparse
from datetime import datetime, timedelta, timezone
import gzip
import csv
import json
from pathlib import Path
import re
import shutil
import sys
import urllib.error
import urllib.parse
import urllib.request

import io
from typing import Any, Iterator
from contextlib import contextmanager

# version of the program:
my_version= "1.0.1" #VERSION#

CONFIG_FILE_PATH = Path.home() / ".archiver-get.json"

HZB_FACILITY_URLS = {
    "BESSY": "https://archiver.bessy.de/BESSY",
    "FASTZC": "https://archiver.bessy.de/FASTZC",
    "MLS": "https://archiver.bessy.de/MLS",
    "bERLinPro": "http://archiver.bessy.de/BPRO",
}
HZB_DEFAULT_BASE_URL = HZB_FACILITY_URLS["BESSY"]

DATA_ENDPOINT_PVS = "retrieval/data/getDataForPVs.json"
DATA_ENDPOINT_META = "retrieval/bpl/getMetadata"
DATA_ENDPOINT_FIND = "retrieval/bpl/getMatchingPVs"

CHUNK_SIZE = 64 * 1024  # 64 KB chunks for memory-efficient streaming
REACHABILITY_TIMEOUT = 5  # Seconds to wait when testing if the server is reachable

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

# Duration Regex for --range: positive integer followed by unit (s, m, h, d, w, M)
DURATION_REGEX = re.compile(r"^\s*(?P<value>\d+)\s*(?P<unit>[smhdwM])\s*$")

DURATION_UNITS_SECONDS = {
    "s": 1,
    "m": 60,
    "h": 3600,
    "d": 86400,
    "w": 7 * 86400,
    "M": 30 * 86400,  # 1M = 30 days
}

DEFAULT_NO_ARGS_DELTA = timedelta(hours=1)
DEFAULT_SINGLE_ANCHOR_DELTA = timedelta(days=1)

# Standard EPICS Alarm Severity strings (from EPICS Base alarm.h)
EPICS_SEVERITIES = {
    0: "NO_ALARM",
    1: "MINOR",
    2: "MAJOR",
    3: "INVALID",
}

# Standard EPICS Alarm Status strings (from EPICS Base alarm.h)
EPICS_STATUSES = {
    0: "NO_ALARM",
    1: "READ",
    2: "WRITE",
    3: "HIHI",
    4: "HIGH",
    5: "LOLO",
    6: "LOW",
    7: "STATE",
    8: "COS",
    9: "COMM",
    10: "TIMEOUT",
    11: "HWLIMIT",
    12: "CALC",
    13: "SCAN",
    14: "LINK",
    15: "SOFT",
    16: "BAD_SUB",
    17: "UDF",
    18: "DISABLE",
    19: "SIMM",
    20: "READ_ACCESS",
    21: "WRITE_ACCESS",
}

# Abbreviations for --map-key in human-readable table mode
ABBREV_DISCONNECTED = ("DISC", "*** disconnected")

EPICS_SEVERITIES_ABBREV = {
    0: ("NO_ALM", "NO_ALARM (Severity)"),
    1: ("MIN", "MINOR (Severity)"),
    2: ("MAJ", "MAJOR (Severity)"),
    3: ("INV", "INVALID (Severity)"),
}

EPICS_STATUSES_ABBREV = {
    0: ("NO_ALM", "NO_ALARM (Status)"),
    1: ("READ", "READ (Status)"),
    2: ("WRITE", "WRITE (Status)"),
    3: ("HIHI", "HIHI (Status)"),
    4: ("HIGH", "HIGH (Status)"),
    5: ("LOLO", "LOLO (Status)"),
    6: ("LOW", "LOW (Status)"),
    7: ("STATE", "STATE (Status)"),
    8: ("COS", "COS (Status)"),
    9: ("COMM", "COMM (Status)"),
    10: ("TMOUT", "TIMEOUT (Status)"),
    11: ("HWLIM", "HWLIMIT (Status)"),
    12: ("CALC", "CALC (Status)"),
    13: ("SCAN", "SCAN (Status)"),
    14: ("LINK", "LINK (Status)"),
    15: ("SOFT", "SOFT (Status)"),
    16: ("BADSUB", "BAD_SUB (Status)"),
    17: ("UDF", "UDF / UNDEFINED (Status)"),
    18: ("DISABL", "DISABLE (Status)"),
    19: ("SIMM", "SIMM (Status)"),
    20: ("RD_ACC", "READ_ACCESS (Status)"),
    21: ("WR_ACC", "WRITE_ACCESS (Status)"),
}

# Reverse lookup tables for matching status/severity names in --map
STATUS_NAME_TO_ID = {name: code for code, name in EPICS_STATUSES.items()}
STATUS_NAME_TO_ID["UNDEFINED"] = 17  # Alias for UDF

SEVERITY_NAME_TO_ID = {name: code for code, name in EPICS_SEVERITIES.items()}

DISCONNECTED_ALIASES = {
    "DISCONNECTED",
    "*** DISCONNECTED",
    "DISC",
}

# Metadata keys from EPICS Archiver Appliance getMetadata that represent Unix epoch seconds
METADATA_TIMESTAMP_KEYS = {
    "creationtime",
    "modificationtime",
    "cnxlostepsecs",
    "cnxregainedepsecs",
    "lastevent",
    "firstevent",
    "lastrotateiontime",
    "lastrotationtime",
}


def load_config_file(config_path: Path = CONFIG_FILE_PATH) -> tuple[dict[str, str], str]:
    """
    Load FACILITY_URLS and DEFAULT_BASE_URL from $HOME/.archiver-get.json.
    Aborts with an error message if the file does not exist or is invalid.
    """
    if not config_path.is_file():
        print(
            f"Error: Without --base-url, the configuration file '{config_path}' is needed.\n"
            f"You can create it using: { Path(sys.argv[0]).name } make-config <URL|HZB>",
            file=sys.stderr,
        )
        sys.exit(1)

    try:
        with open(config_path, "r", encoding="utf-8") as fp:
            data = json.load(fp)
    except (OSError, json.JSONDecodeError) as e:
        print(
            f"Error: Failed to read configuration file '{config_path}': {e}",
            file=sys.stderr,
        )
        sys.exit(1)

    if not isinstance(data, dict):
        print(
            f"Error: Invalid configuration format in '{config_path}' (expected a JSON object).",
            file=sys.stderr,
        )
        sys.exit(1)

    facility_urls = data.get("FACILITY_URLS")
    default_base_url = data.get("DEFAULT_BASE_URL")

    if not isinstance(facility_urls, dict) or not all(
        isinstance(k, str) and isinstance(v, str) and k.strip() and v.strip()
        for k, v in facility_urls.items()
    ):
        print(
            f"Error: Invalid or missing 'FACILITY_URLS' in '{config_path}'.",
            file=sys.stderr,
        )
        sys.exit(1)

    if not isinstance(default_base_url, str) or not default_base_url.strip():
        print(
            f"Error: Invalid or missing 'DEFAULT_BASE_URL' in '{config_path}'.",
            file=sys.stderr,
        )
        sys.exit(1)

    return facility_urls, default_base_url


def build_config_payload(arg: str) -> dict[str, Any]:
    """
    Build the JSON configuration dictionary for 'make-config'.
    If arg is 'HZB', use the HZB facility URLs preset; otherwise treat arg as a URL.
    """
    cleaned = arg.strip()
    if cleaned == "HZB":
        facility_urls = dict(HZB_FACILITY_URLS)
        default_base_url = HZB_DEFAULT_BASE_URL
    else:
        facility_urls = {"default": cleaned}
        default_base_url = facility_urls["default"]

    return {"FACILITY_URLS": facility_urls, "DEFAULT_BASE_URL": default_base_url}

def format_tz_offset(td: timedelta) -> str:
    """
    Format a timezone timedelta as '+HH' / '-HH' (if minutes == 0, matching
    Archiver convention like '+02') or '+HH:MM' / '-HH:MM'.
    """
    total_seconds = int(td.total_seconds())
    sign = "+" if total_seconds >= 0 else "-"
    total_seconds = abs(total_seconds)
    hours, remainder = divmod(total_seconds, 3600)
    minutes = remainder // 60
    if minutes == 0:
        return f"{sign}{hours:02d}"
    return f"{sign}{hours:02d}:{minutes:02d}"


def format_archiver_datetime(dt: datetime) -> str:
    """
    Format a timezone-aware datetime object to the strict ISO 8601 format
    expected by the EPICS Archiver (seconds resolution + timezone offset,
    e.g., '2019-01-31T08:00:00+02').
    """
    dt_sec = dt.replace(microsecond=0)
    offset = dt_sec.utcoffset()
    if offset is None:
        local_dt = dt_sec.astimezone()
        offset = local_dt.utcoffset() or timedelta(0)
    tz_str = format_tz_offset(offset)
    return f"{dt_sec.strftime('%Y-%m-%dT%H:%M:%S')}{tz_str}"


def parse_duration(range_str: str, parser: argparse.ArgumentParser) -> timedelta:
    """
    Parse a duration string in the form '<NUMBER><UNIT>' where UNIT is one of:
    s (seconds), m (minutes), h (hours), d (days), w (weeks), M (months = 30 days).
    """
    match = DURATION_REGEX.match(range_str)
    if not match:
        parser.error(
            f"Invalid --range value '{range_str}'. Expected duration '<NUMBER><UNIT>' "
            "(units: s, m, h, d, w, M; e.g. '10m', '2h', '1M') or 'FROM,TO'."
        )
    value = int(match.group("value"))
    if value <= 0:
        parser.error(f"Invalid --range duration '{range_str}': number must be greater than 0.")
    unit = match.group("unit")
    return timedelta(seconds=value * DURATION_UNITS_SECONDS[unit])


def parse_custom_mappings(
    map_args: list[str] | None,
    parser: argparse.ArgumentParser
) -> tuple[dict[str, str], dict[int, str], dict[int, str], str | None]:
    """
    Parse --map arguments of the form 'KEY->ABBREV,KEY2->ABBREV2'.
    Keys are matched against:
      1. Disconnected state ('disconnected', '*** disconnected')
      2. EPICS Alarm Status names (e.g. 'TIMEOUT', 'UDF', 'UNDEFINED', 'HIGH', ...)
      3. EPICS Alarm Severity names (e.g. 'INVALID', 'MAJOR', 'MINOR', 'NO_ALARM')
      4. EPICS PV names
    Returns: (pv_map, status_map, severity_map, disconnected_abbrev)
    """
    pv_map: dict[str, str] = {}
    status_map: dict[int, str] = {}
    severity_map: dict[int, str] = {}
    disc_abbrev: str | None = None

    if not map_args:
        return pv_map, status_map, severity_map, disc_abbrev

    for raw_arg in map_args:
        for item in raw_arg.split(","):
            item_str = item.strip()
            if not item_str:
                continue
            if "->" not in item_str:
                parser.error(
                    f"Invalid --map entry '{item_str}'. Expected 'NAME->ABBREV' "
                    "(e.g. 'PV1->COL1,TIMEOUT->TO')."
                )
            src, dst = item_str.split("->", 1)
            src = src.strip()
            dst = dst.strip()
            if not src or not dst:
                parser.error(
                    f"Invalid --map entry '{item_str}'. Both name and "
                    f"abbreviation must be non-empty."
                )

            src_upper = src.upper()
            matched_special = False

            if src_upper in DISCONNECTED_ALIASES:
                disc_abbrev = dst
                matched_special = True
            else:
                if src_upper in STATUS_NAME_TO_ID:
                    status_map[STATUS_NAME_TO_ID[src_upper]] = dst
                    matched_special = True
                if src_upper in SEVERITY_NAME_TO_ID:
                    severity_map[SEVERITY_NAME_TO_ID[src_upper]] = dst
                    matched_special = True

            if not matched_special:
                pv_map[src] = dst

    return pv_map, status_map, severity_map, disc_abbrev


def validate_iso8601_date(date_str: str, param_name: str) -> tuple[str, datetime]:
    """
    Validate that date_str strictly follows ISO 8601 format:
    YYYY-MM-DDTHH:MM:SS[.sss][Z|+HH[:MM]|-HH[:MM]]
    If the user omits the timezone, the host's local timezone offset for that
    timestamp is automatically appended.
    Returns (normalized_date_str, parsed_datetime_obj).
    Aborts the program with an error message if invalid.
    """
    # pylint: disable= too-many-locals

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

    try:
        dt = datetime.strptime(dt_part, "%Y-%m-%dT%H:%M:%S")
        if frac_part:
            micros = int(frac_part[1:].ljust(6, "0")[:6])
            dt = dt.replace(microsecond=micros)
    except ValueError as e:
        print(
            f"Error: Invalid calendar date or time for {param_name} ('{date_str}'): {e}",
            file=sys.stderr
        )
        sys.exit(1)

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
    else:
        # No timezone provided by user: determine host's local timezone for this date
        local_dt = dt.astimezone()
        local_offset = local_dt.utcoffset()
        if local_offset is None:
            local_offset = timedelta(0)
        tz_str = format_tz_offset(local_offset)
        dt = dt.replace(tzinfo=timezone(local_offset))
        normalized = f"{normalized}{tz_str}"

    return normalized, dt


def parse_arguments():
    """argument parser."""
    # pylint: disable= too-many-branches
    # pylint: disable= too-many-statements
    epilog_text = (
        "Commands:\n"
        "  get          Fetch archiver data for the specified PV(s)\n"
        "  check        Check if all provided PVs exist in the archiver and exit\n"
        "               (non-zero exit code if any PV is missing)\n"
        "  meta         Fetch and print metadata for all provided PVs without downloading\n"
        "               archive data (can be combined with --json, --table, --csv, --map, "
                        "--map-key)\n"
        "  find         Find PVs matching the given regular expression(s) and exit\n"
        "               (can be combined with --json; non-zero exit code if no PVs match)\n"
        "  make-config  Create $HOME/.archiver-get.json taking either 'HZB' or a base URL\n\n"
        "Configuration:\n"
        "  Without --base-url, the program reads its URLs (FACILITY_URLS and\n"
        "  DEFAULT_BASE_URL) from $HOME/.archiver-get.json.\n"
        "  Use 'make-config HZB' or 'make-config <URL>' to create this file.\n\n"
        "Time range defaults and rules:\n"
        "  - If none of --from, --to, or --range is given, fetches the last 1 hour from now.\n"
        "  - If only --from is given, fetches 1 day starting at --from.\n"
        "  - If only --to is given, fetches 1 day ending at --to.\n"
        "  - --range accepts either 'FROM,TO' timestamps or a duration '<NUMBER><UNIT>'\n"
        "    with units: s (seconds), m (minutes), h (hours), d (days), w (weeks),\n"
        "    M (months, where 1M = 30 days). Examples: 45s, 10m, 2h, 3d, 2w, 1M.\n"
        "  - Duration --range can be combined with either --from (anchors start) or\n"
        "    --to (anchors end), but not both."
    )
    parser = argparse.ArgumentParser(
        description=(
            "Download PV data from an EPICS Archiver Appliance in camonitor (default), "
            "table, CSV, or JSON format. Without --base-url, archiver URLs are read "
            "from $HOME/.archiver-get.json."
        ),
        epilog=epilog_text,
        formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--version",
                        action="version",
                        version= f"%(prog)s {my_version}")
    parser.add_argument(
        "-o", "--output",
        default=None,
        help="Specify output FILE (default: print to standard output)"
    )
    parser.add_argument(
        "-b", "--base-url",
        default=None,
        help=(
            "Specify archiver base URL directly (if not given, URLs are read "
            "from $HOME/.archiver-get.json)"
        )
    )
    parser.add_argument(
        "-f", "--facility",
        default=None,
        help=(
            "Specify facility from $HOME/.archiver-get.json to set the archiver "
            "base URL (case is ignored, e.g. upper or lower case). "
            "Cannot be combined with --base-url."
        )
    )
    parser.add_argument(
        "-s", "--from",
        dest="from_date",
        help=(
            "Start date in ISO 8601 format (e.g. 2019-01-31T08:00:00+02). "
            "If given alone without --to or --range, defaults to a 1-day range starting at --from."
        )
    )
    parser.add_argument(
        "-e", "--to",
        dest="to_date",
        help=(
            "End date in ISO 8601 format (e.g. 2019-01-31T08:01:00+02). "
            "If given alone without --from or --range, defaults to a 1-day range ending at --to."
        )
    )
    parser.add_argument(
        "-r", "--range",
        dest="date_range",
        help=(
            "Specify date range either as 'FROM,TO' or as a duration "
            "'<NUMBER><UNIT>' (s=seconds, m=minutes, h=hours, d=days, "
            "w=weeks, M=months [30 days]; e.g. 10m, 2h, 1M). "
            "Anchors to 'now' unless --from or --to is specified."
        )
    )
    format_group = parser.add_mutually_exclusive_group()
    format_group.add_argument(
        "--json",
        action="store_true",
        help="Return data in raw JSON format instead of the default camonitor format"
    )
    format_group.add_argument(
        "--table",
        action="store_true",
        help="Format output as a human-readable aligned table with a column for each PV"
    )
    format_group.add_argument(
        "--csv",
        action="store_true",
        help="Format output as semicolon-separated CSV with a column for each PV"
    )
    parser.add_argument(
        "--map",
        dest="custom_maps",
        action="append",
        metavar="MAPPING",
        help=(
            "In --table or --csv mode, specify custom abbreviations for PV "
            "column headers, alarm statuses/severities, or 'disconnected' in "
            "the form 'PV1->COL1,PV2->COL2,TIMEOUT->TMO,disconnected->DISC'. "
            "Can be specified multiple times."
        )
    )
    parser.add_argument(
        "--map-key",
        action="store_true",
        help="In --table mode, abbreviate PV column headers and status/alarm "
             "flags and print a legend below"
    )
    parser.add_argument(
        "--forward-fill",
        action="store_true",
        help="In --table or --csv mode, fill missing cells with the most "
             "recent known value of each PV"
    )
    parser.add_argument(
        "--include-initial",
        action="store_true",
        help="In camonitor, table, or csv mode, include the initial "
             "Archiver sample prior to --from"
    )
    parser.add_argument(
        "-v", "--verbose",
        action="store_true",
        help="Show what the script does (printed to stderr)"
    )
    parser.add_argument(
        "-n", "--dry-run", "--dry_run",
        dest="dry_run",
        action="store_true",
        help="Just show what the script would do"
    )
    parser.add_argument(
        "command",
        metavar="COMMAND",
        choices=("get", "check", "meta", "find", "make-config"),
        help=(
            "Action to perform: 'get' (fetch PV archive data), "
            "'check' (check if PVs exist), "
            "'meta' (fetch PV metadata), or "
            "'find' (find PVs matching regex), or "
            "'make-config' (create $HOME/.archiver-get.json with <URL> or 'HZB')"
        )
    )
    parser.add_argument(
        "pvs",
        metavar="PV",
        nargs="+",
        help=(
            "One or more EPICS Process Variable names (or regular expressions when "
            "'find' is used, or a single argument '<URL>|HZB' when 'make-config' is used)"
        )
    )

    args = parser.parse_args()

    args.check = args.command == "check"
    args.metadata = args.command == "meta"
    args.find = args.command == "find"
    args.make_config = args.command == "make-config"

    if args.facility is not None and args.base_url is not None:
        print("Error: --base-url overrides --facility.", file=sys.stderr)
        sys.exit(1)

    if args.make_config:
        if len(args.pvs) != 1:
            parser.error("command 'make-config' requires exactly one argument: <URL> or 'HZB'")
        if args.base_url is not None or args.facility is not None:
            parser.error("command 'make-config' cannot be combined with --base-url or --facility")
        if args.from_date or args.to_date or args.date_range:
            parser.error("command 'make-config' cannot be combined with --from, --to, or --range")
        if args.json or args.table or args.csv:
            parser.error("command 'make-config' cannot be combined with --json, --table, or --csv")
        if args.custom_maps or args.map_key or args.forward_fill or args.include_initial:
            parser.error(
                "command 'make-config' cannot be combined with table/data formatting options"
            )
        if args.output is not None:
            parser.error("command 'make-config' cannot be combined with --output")
        args.config_arg = args.pvs[0]
        return args

    if args.check:
        if args.json or args.table or args.csv:
            parser.error("command 'check' cannot be combined with --json, --table, or --csv")
        if args.custom_maps or args.map_key or args.forward_fill or args.include_initial:
            parser.error("command 'check' cannot be combined with table/data formatting options")

    if args.metadata:
        if args.forward_fill:
            parser.error("argument --forward-fill is not applicable with command 'meta'")
        if args.include_initial:
            parser.error("argument --include-initial is not applicable with command 'meta'")

    if args.find:
        if args.table or args.csv:
            parser.error("command 'find' cannot be combined with --table or --csv")
        if args.custom_maps or args.map_key or args.forward_fill or args.include_initial:
            parser.error("command 'find' cannot be combined with table/data formatting options")

    if args.custom_maps and not (args.table or args.csv):
        parser.error("argument --map is only allowed with --table or --csv")

    if args.map_key and not args.table:
        parser.error("argument --map-key is only allowed with --table")

    if args.forward_fill and not (args.table or args.csv):
        parser.error("argument --forward-fill is only allowed with --table or --csv")

    (
        args.custom_pv_map,
        args.custom_status_map,
        args.custom_severity_map,
        args.custom_disc_abbrev,
    ) = parse_custom_mappings(args.custom_maps, parser)

    if args.base_url is None:
        facility_urls, default_base_url = load_config_file(CONFIG_FILE_PATH)
        if args.facility is not None:
            facility_lookup = {k.lower(): v for k, v in facility_urls.items()}
            facility_key = args.facility.strip().lower()
            if facility_key not in facility_lookup:
                facilities_list_str = ", ".join(facility_urls.keys())
                parser.error(
                    f"Unknown facility '{args.facility}'. "
                    f"Known facilities in {CONFIG_FILE_PATH} are: "
                    f"{facilities_list_str} (case-insensitive)."
                )
            args.base_url = facility_lookup[facility_key]
        else:
            args.base_url = default_base_url

    if args.from_date and args.to_date and args.date_range:
        parser.error("Cannot specify --from, --to, and --range simultaneously.")

    duration_delta = None
    if args.date_range:
        if "," in args.date_range:
            if args.from_date or args.to_date:
                parser.error("Cannot combine 'FROM,TO' --range format with --from or --to.")
            parts = args.date_range.split(",", 1)
            if len(parts) != 2 or not parts[0].strip() or not parts[1].strip():
                parser.error("Invalid --range format. Expected 'FROM,TO' or '<NUMBER><UNIT>'.")
            args.from_date, args.to_date = parts[0].strip(), parts[1].strip()
        else:
            duration_delta = parse_duration(args.date_range, parser)

    if args.from_date and args.to_date:
        # Both --from and --to explicitly provided (or unpacked from --range FROM,TO)
        args.from_date, from_dt = validate_iso8601_date(args.from_date, "--from")
        args.to_date, to_dt = validate_iso8601_date(args.to_date, "--to")
    elif args.from_date:
        # Anchored at --from: use --range duration if given, else 1 day
        args.from_date, from_dt = validate_iso8601_date(args.from_date, "--from")
        delta = duration_delta if duration_delta is not None else DEFAULT_SINGLE_ANCHOR_DELTA
        to_dt = from_dt + delta
        args.to_date = format_archiver_datetime(to_dt)
    elif args.to_date:
        # Anchored at --to: use --range duration if given, else 1 day
        args.to_date, to_dt = validate_iso8601_date(args.to_date, "--to")
        delta = duration_delta if duration_delta is not None else DEFAULT_SINGLE_ANCHOR_DELTA
        from_dt = to_dt - delta
        args.from_date = format_archiver_datetime(from_dt)
    else:
        # Neither --from nor --to given: anchor end at local 'now' (seconds resolution)
        now_dt = datetime.now().astimezone().replace(microsecond=0)
        delta = duration_delta if duration_delta is not None else DEFAULT_NO_ARGS_DELTA
        to_dt = now_dt
        from_dt = to_dt - delta
        args.from_date = format_archiver_datetime(from_dt)
        args.to_date = format_archiver_datetime(to_dt)

    # Both from_dt and to_dt are now guaranteed to be timezone-aware
    if from_dt > to_dt:
        print(
            f"Error: Start date ({args.from_date}) cannot be after end date ({args.to_date}).",
            file=sys.stderr
        )
        sys.exit(1)

    args.from_epoch = from_dt.timestamp()
    args.to_epoch = to_dt.timestamp()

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


def build_data_url(base_url: str, pvs: list, from_date: str, to_date: str) -> str:
    """Construct the full EPICS Archiver data retrieval URL."""
    clean_base = base_url.rstrip("/")

    query_parts = [f"pv={encode_param(pv)}" for pv in pvs]
    query_parts.append(f"from={encode_param(from_date)}")
    query_parts.append(f"to={encode_param(to_date)}")

    query_string = "&".join(query_parts)
    return f"{clean_base}/{DATA_ENDPOINT_PVS}?{query_string}"


def build_metadata_url(base_url: str, pv: str) -> str:
    """
    Construct the retrieval/bpl/getMetadata URL from the archiver base_url.
    Example:
      https://archiver.bessy.de/BESSY
      -> https://archiver.bessy.de/BESSY/retrieval/bpl/getMetadata?pv=...
    """
    clean_base = base_url.rstrip("/")
    return f"{clean_base}/{DATA_ENDPOINT_META}?pv={encode_param(pv)}"


def build_find_url(base_url: str, regex: str) -> str:
    r"""
    Construct the retrieval/bpl/getMatchingPVs URL from the archiver base_url.
    Example:
      https://archiver.bessy.de/BESSY
      -> https://archiver.bessy.de/BESSY/retrieval/bpl/getMatchingPVs?regex=...
    Note: Square brackets and other regex metacharacters (like [, ], {, }, |, ^, \)
    must be percent-encoded in the query string so Apache Tomcat does not reject
    the request with HTTP 400 Bad Request.
    """
    clean_base = base_url.rstrip("/")
    encoded_regex = urllib.parse.quote(regex, safe=":*")
    return f"{clean_base}/{DATA_ENDPOINT_FIND}?regex={encoded_regex}"


def check_server_reachable(base_url: str, verbose: bool = False):
    """
    Perform a quick connectivity test against the web server at base_url.
    Any HTTP response (including 4xx/5xx on the base path) proves the server
    is reachable over the network. If the connection fails or times out,
    abort with an error message showing the unreachable URL.
    """
    test_url = base_url.rstrip("/")
    req = urllib.request.Request(
        test_url,
        headers={"User-Agent": "EPICS-Archiver-Python-Client/1.0"},
        method="HEAD"
    )
    # pylint: disable= broad-except
    try:
        with urllib.request.urlopen(req, timeout=REACHABILITY_TIMEOUT) as response:
            if verbose:
                print(f"Server Reachable : {test_url} (HTTP {response.status})", file=sys.stderr)
    except urllib.error.HTTPError as e:
        # An HTTPError (e.g. 404 or 405 on the base URL) still means the web server responded
        if verbose:
            print(f"Server Reachable : {test_url} (HTTP {e.code})", file=sys.stderr)
    except urllib.error.URLError as e:
        print(
            f"Error: Web server at '{test_url}' is not reachable ({e.reason}).",
            file=sys.stderr
        )
        sys.exit(1)
    except Exception as e:
        print(
            f"Error: Web server at '{test_url}' is not reachable ({e}).",
            file=sys.stderr
        )
        sys.exit(1)

@contextmanager
def open_url_stream(
    url: str, verbose: bool = False
) -> Iterator[io.BufferedIOBase]:
    """
    Context manager that opens an HTTP GET request with gzip compression support
    and yields the decompressed byte stream.
    """
    headers = {
        "Accept-Encoding": "gzip",
        "Accept": "application/json",
        "User-Agent": "EPICS-Archiver-Python-Client/1.0"
    }
    req = urllib.request.Request(url, headers=headers, method="GET")

    with urllib.request.urlopen(req) as response:
        content_encoding = response.info().get("Content-Encoding", "").lower()

        if verbose:
            print(f"HTTP GET         : {url}", file=sys.stderr)
            print(f"HTTP Status      : {response.status} {response.reason}", file=sys.stderr)
            print(f"Content-Encoding : "
                  f"{content_encoding or 'none (uncompressed)'}",
                  file=sys.stderr)

        if "gzip" in content_encoding:
            with gzip.GzipFile(fileobj=response, mode="rb") as gz_stream:
                yield gz_stream
        else:
            yield response


def download_raw_stream(url: str, output_file: str | None, verbose: bool = False) -> None:
    """Stream raw response directly to a file or standard output."""
    try:
        with open_url_stream(url, verbose=verbose) as stream:
            if output_file:
                with open(output_file, "wb") as out_fp:
                    shutil.copyfileobj(stream, out_fp, length=CHUNK_SIZE)
            else:
                shutil.copyfileobj(stream, sys.stdout.buffer, length=CHUNK_SIZE)
                sys.stdout.buffer.flush()
    except urllib.error.HTTPError as e:
        print(f"Error: HTTP {e.code} - {e.reason} for URL: {url}", file=sys.stderr)
        sys.exit(1)
    except urllib.error.URLError as e:
        print(f"Error: Failed to reach server - {e.reason}", file=sys.stderr)
        sys.exit(1)
    except OSError as e:
        print(f"Error: File or I/O failure - {e}", file=sys.stderr)
        sys.exit(1)


def fetch_json(url: str, verbose: bool = False) -> Any:
    """Fetch and parse JSON from a URL."""
    try:
        with open_url_stream(url, verbose=verbose) as stream:
            return json.load(stream)
    except urllib.error.HTTPError as e:
        print(f"Error: HTTP {e.code} - {e.reason} for URL: {url}", file=sys.stderr)
        sys.exit(1)
    except urllib.error.URLError as e:
        print(f"Error: Failed to reach server - {e.reason}", file=sys.stderr)
        sys.exit(1)
    except json.JSONDecodeError as e:
        print(f"Error: Failed to parse JSON from {url}: {e}", file=sys.stderr)
        sys.exit(1)


def fetch_pv_metadata(base_url: str, pv: str, verbose: bool = False) -> dict[str, Any]:
    """
    Fetch metadata for a single PV. If metadata retrieval fails (e.g. 404),
    return an empty dict gracefully so data formatting can still proceed.
    """
    meta_url = build_metadata_url(base_url, pv)
    try:
        with open_url_stream(meta_url, verbose=verbose) as stream:
            data = json.load(stream)
            if isinstance(data, dict):
                return data
            return {}
    except (urllib.error.URLError, json.JSONDecodeError, OSError) as e:
        if verbose:
            print(f"Warning: Could not fetch metadata for {pv} ({e})", file=sys.stderr)
        return {}


def extract_enum_labels(metadata: dict) -> dict[int, str]:
    """
    Extract ENUM_<N> labels from getMetadata response into a {int_index: label_str} dict.
    """
    enum_map = {}
    for key, val in metadata.items():
        if key.startswith("ENUM_"):
            idx_str = key[5:]
            if idx_str.isdigit():
                enum_map[int(idx_str)] = str(val)
    return enum_map


def format_camonitor_timestamp(secs: int, nanos: int) -> str:
    """
    Convert Unix epoch seconds and nanoseconds into local time string
    formatted like camonitor: 'YYYY-MM-DD HH:MM:SS.ffffff' (rounded to nearest microsecond).
    """
    micros = int((int(nanos) + 500) // 1000)
    if micros >= 1_000_000:
        secs += 1
        micros -= 1_000_000
    dt = datetime.fromtimestamp(secs)
    return f"{dt.strftime('%Y-%m-%d %H:%M:%S')}.{micros:06d}"


def is_metadata_timestamp_key(key: str) -> bool:
    """
    Determine whether a metadata field key represents an epoch timestamp.
    """
    key_lower = key.lower()
    if key_lower in METADATA_TIMESTAMP_KEYS:
        return True
    if key_lower.endswith("time") or key_lower.endswith("epsecs") or \
       key_lower.endswith("timestamp"):
        return True
    return False


def format_metadata_value(key: str, val) -> str:
    """
    Format a single metadata field value for human-readable output.
    Converts Unix epoch timestamps (in seconds or milliseconds) to human-readable local dates/times.
    """
    if val is None:
        return ""

    if is_metadata_timestamp_key(key):
        try:
            num_val = float(str(val).strip())
            if num_val <= 0:
                return str(val)
            # Handle millisecond timestamps if greater than year 3000 in seconds
            if num_val > 32503680000:
                num_val = num_val / 1000.0
            secs = int(num_val)
            frac = num_val - secs
            nanos = int(round(frac * 1_000_000_000))
            if nanos > 0:
                return format_camonitor_timestamp(secs, nanos)
            dt = datetime.fromtimestamp(secs)
            return dt.strftime("%Y-%m-%d %H:%M:%S")
        except (ValueError, TypeError, OSError, OverflowError):
            return str(val)

    return str(val)


def build_pv_column_headers(
    pvs: list[str],
    custom_pv_map: dict[str, str] | None = None,
    abbreviate: bool = False
) -> list[str]:
    """
    Build PV column headers using custom --map first, then auto-abbreviating
    remaining unmapped PVs as PV1, PV2, ... if --map-key (abbreviate) is active.
    """
    pv_headers: list[str] = []
    used_headers: set[str] = set()
    if custom_pv_map:
        used_headers.update(custom_pv_map.values())

    for i, pv in enumerate(pvs):
        if custom_pv_map and pv in custom_pv_map:
            pv_headers.append(custom_pv_map[pv])
        elif abbreviate:
            auto_idx = i + 1
            candidate = f"PV{auto_idx}"
            while candidate in used_headers:
                auto_idx += 1
                candidate = f"PV{auto_idx}"
            used_headers.add(candidate)
            pv_headers.append(candidate)
        else:
            pv_headers.append(pv)

    return pv_headers


def process_check_pvs(
    base_url: str,
    pvs: list[str],
    output_file: str | None,
    verbose: bool = False
) -> bool:
    """
    Check if each PV exists in the archiver by querying its metadata.
    Prints '<PV>: OK' or '<PV>: NOT FOUND' for each PV.
    Returns True if all PVs exist, False if one or more PVs do not exist.
    """
    all_exist = True
    metadata_cache: dict[str, dict] = {}

    # pylint: disable= consider-using-with
    out_fp = open(output_file, "w", encoding="utf-8") if output_file else sys.stdout
    try:
        for pv in pvs:
            if pv not in metadata_cache:
                metadata_cache[pv] = fetch_pv_metadata(base_url, pv, verbose=verbose)
            meta = metadata_cache[pv]
            if meta:
                out_fp.write(f"{pv}: OK\n")
            else:
                out_fp.write(f"{pv}: NOT FOUND\n")
                all_exist = False
    finally:
        if output_file:
            out_fp.close()

    return all_exist


def process_find_pvs(
    base_url: str,
    patterns: list[str],
    output_file: str | None,
    json_mode: bool = False,
    verbose: bool = False
) -> bool:
    """
    Query the archiver for PVs matching each regular expression in patterns.
    Each pattern is tested separately.
    - In default human-readable mode, prints one matching PV per line.
    - In --json mode, prints the raw JSON list (for a single pattern) or a JSON
      object mapping each pattern to its list of matching PVs (for multiple patterns).
    Returns True if at least one matching PV was found across the given pattern(s),
    or False if no matching PVs were found.
    """
    results_by_pattern: dict[str, list[str]] = {}
    any_found = False

    for pattern in patterns:
        find_url = build_find_url(base_url, pattern)
        data = fetch_json(find_url, verbose=verbose)
        if isinstance(data, list):
            matches = [str(item) for item in data]
        else:
            matches = []
        results_by_pattern[pattern] = matches
        if matches:
            any_found = True

    # pylint: disable= consider-using-with
    out_fp = open(output_file, "w", encoding="utf-8") if output_file else sys.stdout
    try:
        if json_mode:
            if len(patterns) == 1:
                out_fp.write(json.dumps(results_by_pattern[patterns[0]], indent=2) + "\n")
            else:
                out_fp.write(json.dumps(results_by_pattern, indent=2) + "\n")
        else:
            for pattern in patterns:
                for pv in results_by_pattern[pattern]:
                    out_fp.write(f"{pv}\n")
    finally:
        if output_file:
            out_fp.close()

    return any_found


def process_metadata_output(
    base_url: str,
    pvs: list[str],
    output_file: str | None,
    json_mode: bool = False,
    table_mode: bool = False,
    csv_mode: bool = False,
    map_key: bool = False,
    custom_pv_map: dict[str, str] | None = None,
    verbose: bool = False
) -> bool:
    """
    Fetch metadata for all provided PVs and output in:
      1. Raw JSON mode (--json): unmodified JSON from the archiver.
      2. Table / CSV mode (--table / --csv): PVs as columns and metadata fields as rows,
         supporting --map and --map-key.
      3. Default human-readable mode: section per PV with formatted timestamps.
    Returns True if all PVs were found, False if any PV was not found.
    """
    # pylint: disable= too-many-arguments
    # pylint: disable= too-many-positional-arguments
    # pylint: disable= too-many-statements
    # pylint: disable= too-many-locals
    # pylint: disable= too-many-branches
    metadata_by_pv: dict[str, dict] = {}
    all_exist = True

    for pv in pvs:
        if pv not in metadata_by_pv:
            metadata_by_pv[pv] = fetch_pv_metadata(base_url, pv, verbose=verbose)
        if not metadata_by_pv[pv]:
            all_exist = False

    # pylint: disable= consider-using-with
    out_fp = open(output_file, "w", encoding="utf-8",
                  newline="" if csv_mode else None) if output_file \
                                                    else sys.stdout
    # pylint: disable= too-many-nested-blocks
    try:
        if json_mode:
            if len(pvs) == 1:
                pv = pvs[0]
                raw_obj = metadata_by_pv[pv] if metadata_by_pv[pv] else {}
                out_fp.write(json.dumps(raw_obj, indent=2) + "\n")
            else:
                combined = {
                    pv: (metadata_by_pv[pv] if metadata_by_pv[pv] else None)
                    for pv in pvs
                }
                out_fp.write(json.dumps(combined, indent=2) + "\n")
        elif table_mode or csv_mode:
            abbreviate = map_key and not csv_mode
            pv_headers = build_pv_column_headers(
                pvs=pvs,
                custom_pv_map=custom_pv_map,
                abbreviate=abbreviate
            )
            headers = ["field"] + pv_headers

            # Collect all unique metadata keys across all found PVs
            # Keep 'pvName' first if present, then sort remaining keys alphabetically
            all_keys_set: set[str] = set()
            for pv in pvs:
                all_keys_set.update(metadata_by_pv[pv].keys())

            ordered_keys: list[str] = []
            if "pvName" in all_keys_set:
                ordered_keys.append("pvName")
                all_keys_set.remove("pvName")
            ordered_keys.extend(sorted(all_keys_set))

            rows: list[list[str]] = []
            if not ordered_keys and not all_exist:
                # No metadata fields at all (all PVs missing): show a status row
                rows.append(["status"] + ["OK" if metadata_by_pv[pv] \
                                          else "NOT FOUND" for pv in pvs])
            else:
                if not all_exist:
                    rows.append(["status"] + ["OK" if metadata_by_pv[pv] \
                                              else "NOT FOUND" for pv in pvs])
                for key in ordered_keys:
                    row_cells: list[str] = [key]
                    for pv in pvs:
                        meta = metadata_by_pv[pv]
                        if not meta:
                            row_cells.append("NOT FOUND")
                        elif key in meta:
                            row_cells.append(format_metadata_value(key, meta[key]))
                        else:
                            row_cells.append("")
                    rows.append(row_cells)

            if csv_mode:
                writer = csv.writer(out_fp, delimiter=";", lineterminator="\n")
                writer.writerow(headers)
                writer.writerows(rows)
            else:
                num_cols = len(headers)
                col_widths = [len(h) for h in headers]
                for row in rows:
                    for i in range(num_cols):
                        if len(row[i]) > col_widths[i]:
                            col_widths[i] = len(row[i])

                header_line = " | ".join(headers[i].ljust(col_widths[i]) for i in range(num_cols))
                sep_line = "-+-".join("-" * col_widths[i] for i in range(num_cols))
                out_fp.write(f"{header_line}\n")
                out_fp.write(f"{sep_line}\n")

                for row in rows:
                    row_line = " | ".join(row[i].ljust(col_widths[i]) for i in range(num_cols))
                    out_fp.write(f"{row_line}\n")

                if abbreviate:
                    out_fp.write("\nMap Keys (PV Columns):\n")
                    key_width = max((len(h) for h in pv_headers), default=3)
                    for hdr, pv_name in zip(pv_headers, pvs):
                        out_fp.write(f"  {hdr:<{key_width}} = {pv_name}\n")
        else:
            for idx, pv in enumerate(pvs):
                if idx > 0:
                    out_fp.write("\n")
                meta = metadata_by_pv[pv]
                if not meta:
                    out_fp.write(f"{pv}: NOT FOUND\n")
                    continue

                out_fp.write(f"{pv}:\n")
                keys = list(meta.keys())
                ordered_keys = []
                if "pvName" in meta:
                    ordered_keys.append("pvName")
                ordered_keys.extend(sorted(k for k in keys if k != "pvName"))
                key_width = max((len(k) for k in ordered_keys), default=0)
                for k in ordered_keys:
                    val_str = format_metadata_value(k, meta[k])
                    out_fp.write(f"  {k:<{key_width}} : {val_str}\n")
    finally:
        if output_file:
            out_fp.close()

    return all_exist


def format_value(val, enum_map: dict[int, str], prec: int | None) -> str:
    """Format a PV's value using enum labels if available, or numeric value."""
    if enum_map and isinstance(val, int) and val in enum_map:
        return enum_map[val]
    if isinstance(val, float) and prec is not None and prec >= 0:
        return f"{val:.{prec}f}"
    if isinstance(val, list):
        return f"{len(val)} " + " ".join(str(x) for x in val)
    return str(val)


def format_alarm(
    status: int,
    severity: int,
    abbreviate: bool = False,
    custom_status_map: dict[int, str] | None = None,
    custom_severity_map: dict[int, str] | None = None,
    used_abbrevs: dict[str, str] | None = None
) -> str:
    """
    Return the EPICS alarm string (e.g. 'TIMEOUT INVALID') if status or severity
    is non-zero, or empty string if NO_ALARM. Supports custom --map and --map-key abbreviations.
    """
    # pylint: disable= too-many-positional-arguments
    # pylint: disable= too-many-arguments
    if severity == 0 and status == 0:
        return ""

    # Determine Status token and description
    if custom_status_map and status in custom_status_map:
        stat_token = custom_status_map[status]
        _, stat_desc = EPICS_STATUSES_ABBREV.get(
            status, (stat_token, f"{EPICS_STATUSES.get(status, f'STAT_{status}')} (Status)")
        )
        if used_abbrevs is not None:
            used_abbrevs[stat_token] = stat_desc
    elif abbreviate:
        stat_token, stat_desc = EPICS_STATUSES_ABBREV.get(
            status, (f"ST_{status}", f"STAT_{status} (Status)")
        )
        if used_abbrevs is not None:
            used_abbrevs[stat_token] = stat_desc
    else:
        stat_token = EPICS_STATUSES.get(status, f"STAT_{status}")

    # Determine Severity token and description
    if custom_severity_map and severity in custom_severity_map:
        sev_token = custom_severity_map[severity]
        _, sev_desc = EPICS_SEVERITIES_ABBREV.get(
            severity, (sev_token, f"{EPICS_SEVERITIES.get(severity, f'SEV_{severity}')} (Severity)")
        )
        if used_abbrevs is not None:
            used_abbrevs[sev_token] = sev_desc
    elif abbreviate:
        sev_token, sev_desc = EPICS_SEVERITIES_ABBREV.get(
            severity, (f"SV_{severity}", f"SEV_{severity} (Severity)")
        )
        if used_abbrevs is not None:
            used_abbrevs[sev_token] = sev_desc
    else:
        sev_token = EPICS_SEVERITIES.get(severity, f"SEV_{severity}")

    return f"{stat_token} {sev_token}"


def collect_archiver_events(
    base_url: str,
    data_url: str,
    abbreviate: bool = False,
    custom_status_map: dict[int, str] | None = None,
    custom_severity_map: dict[int, str] | None = None,
    custom_disc_abbrev: str | None = None,
    verbose: bool = False
) -> tuple[list[tuple[int, int, int, str, str]], dict[str, str]]:
    """
    Fetch JSON archive data and PV metadata, synthesize events (including
    connection loss from cnxlostepsecs), and return:
      (events_list, used_abbreviations_dict)
    Each item in events_list is:
      (secs, nanos, event_type_order, pv_name, formatted_cell_text)
    where event_type_order is 0 for disconnected and 1 for value events.
    """
    # pylint: disable= too-many-positional-arguments
    # pylint: disable= too-many-arguments
    # pylint: disable= too-many-branches
    # pylint: disable= too-many-locals
    # pylint: disable= too-many-statements
    payload = fetch_json(data_url, verbose=verbose)
    if not isinstance(payload, list):
        print("Error: Unexpected JSON structure from archiver (expected a list).", file=sys.stderr)
        sys.exit(1)

    events = []
    metadata_cache = {}
    used_abbrevs: dict[str, str] = {}

    for pv_block in payload:
        meta = pv_block.get("meta", {})
        pv_name = meta.get("name", "UNKNOWN_PV")
        data_points = pv_block.get("data", [])

        # Parse PREC from inline meta if available
        prec = None
        if "PREC" in meta:
            try:
                prec = int(float(meta["PREC"]))
            except (ValueError, TypeError):
                prec = None

        # Fetch full metadata from /bpl/getMetadata for ENUM labels
        if pv_name not in metadata_cache:
            metadata_cache[pv_name] = fetch_pv_metadata(base_url, pv_name, verbose=verbose)
        full_meta = metadata_cache[pv_name]
        enum_map = extract_enum_labels(full_meta)

        for point in data_points:
            secs = int(point.get("secs", 0))
            nanos = int(point.get("nanos", 0))
            val = point.get("val", "")
            severity = int(point.get("severity", 0))
            status = int(point.get("status", 0))
            fields = point.get("fields", {})

            # Check for connection loss event prior to this sample
            if isinstance(fields, dict) and "cnxlostepsecs" in fields:
                raw_lost = str(fields["cnxlostepsecs"]).strip()
                try:
                    if "." in raw_lost:
                        lost_sec_str, lost_frac_str = raw_lost.split(".", 1)
                        lost_secs = int(lost_sec_str)
                        lost_nanos = int(lost_frac_str.ljust(9, "0")[:9])
                    else:
                        lost_secs = int(raw_lost)
                        lost_nanos = 0
                    if custom_disc_abbrev is not None:
                        _, disc_desc = ABBREV_DISCONNECTED
                        used_abbrevs[custom_disc_abbrev] = disc_desc
                        disc_text = custom_disc_abbrev
                    elif abbreviate:
                        disc_code, disc_desc = ABBREV_DISCONNECTED
                        used_abbrevs[disc_code] = disc_desc
                        disc_text = disc_code
                    else:
                        disc_text = "*** disconnected"
                    events.append((lost_secs, lost_nanos, 0, pv_name, disc_text))
                except ValueError:
                    pass

            val_str = format_value(val, enum_map, prec)
            alarm_str = format_alarm(
                status,
                severity,
                abbreviate=abbreviate,
                custom_status_map=custom_status_map,
                custom_severity_map=custom_severity_map,
                used_abbrevs=used_abbrevs
            )
            if alarm_str:
                display_rhs = f"{val_str} {alarm_str}"
            else:
                display_rhs = val_str

            events.append((secs, nanos, 1, pv_name, display_rhs))

    return events, used_abbrevs


def process_camonitor_output(
    base_url: str,
    data_url: str,
    output_file: str | None,
    from_epoch: float | None = None,
    include_initial: bool = False,
    verbose: bool = False
):
    """
    Fetch archive events, filter and sort chronologically (and by PV name on
    identical timestamps), and output lines formatted like EPICS camonitor.
    """
    # pylint: disable= too-many-arguments
    # pylint: disable= too-many-positional-arguments
    events, _ = collect_archiver_events(
        base_url=base_url,
        data_url=data_url,
        abbreviate=False,
        verbose=verbose
    )

    # Filter out the Archiver's pre-range initial sample unless --include-initial is set
    if from_epoch is not None and not include_initial:
        events = [
            e for e in events
            if (e[0] + e[1] / 1e9) >= from_epoch
        ]

    # Sort chronologically by (secs, nanos), then event_type_order (disconnected before value),
    # then alphabetically by pv_name when timestamps are identical.
    events.sort(key=lambda e: (e[0], e[1], e[2], e[3]))

    # pylint: disable= consider-using-with
    out_fp = open(output_file, "w", encoding="utf-8") if output_file else sys.stdout
    try:
        for secs, nanos, _, pv_name, rhs in events:
            ts_str = format_camonitor_timestamp(secs, nanos)
            # Standard camonitor left-aligns the PV name to at least 30 characters
            out_fp.write(f"{pv_name:<30} {ts_str} {rhs}\n")
    finally:
        if output_file:
            out_fp.close()


def process_tabular_output(
    base_url: str,
    data_url: str,
    pvs: list[str],
    output_file: str | None,
    from_epoch: float | None = None,
    include_initial: bool = False,
    forward_fill: bool = False,
    csv_mode: bool = False,
    map_key: bool = False,
    custom_pv_map: dict[str, str] | None = None,
    custom_status_map: dict[int, str] | None = None,
    custom_severity_map: dict[int, str] | None = None,
    custom_disc_abbrev: str | None = None,
    verbose: bool = False
):
    """
    Build a timestamp-aligned table with columns ordered as given on the command line:
      time | <PV1> | <PV2> | ...
    Supports sparse (default) or forward-fill mode, and outputs either a human-readable
    aligned table (with optional --map-key legend) or a semicolon-delimited CSV.
    """
    # pylint: disable= too-many-statements
    # pylint: disable= too-many-arguments
    # pylint: disable= too-many-positional-arguments
    # pylint: disable= too-many-branches
    # pylint: disable= too-many-locals
    abbreviate = map_key and not csv_mode
    events, used_abbrevs = collect_archiver_events(
        base_url=base_url,
        data_url=data_url,
        abbreviate=abbreviate,
        custom_status_map=custom_status_map,
        custom_severity_map=custom_severity_map,
        custom_disc_abbrev=custom_disc_abbrev,
        verbose=verbose
    )

    # Keep Unique PVs in exact command-line order while mapping column indices
    pv_to_indices: dict[str, list[int]] = {}
    for idx, pv in enumerate(pvs):
        pv_to_indices.setdefault(pv, []).append(idx)

    num_pvs = len(pvs)

    # Sort chronologically by (secs, nanos, event_type_order)
    events.sort(key=lambda e: (e[0], e[1], e[2]))

    # Group events by exact (secs, nanos) timestamp
    grouped_timestamps: list[tuple[int, int, dict[str, str]]] = []
    current_key: tuple[int, int] | None = None
    current_updates: dict[str, str] = {}

    for secs, nanos, _, pv_name, rhs in events:
        key = (secs, nanos)
        if key != current_key:
            if current_key is not None:
                grouped_timestamps.append((current_key[0], current_key[1], current_updates))
            current_key = key
            current_updates = {}
        # If both disconnected (0) and a value (1) share the exact same timestamp,
        # value (1) comes second and updates the cell for that timestamp.
        current_updates[pv_name] = rhs

    if current_key is not None:
        grouped_timestamps.append((current_key[0], current_key[1], current_updates))

    rows: list[list[str]] = []
    last_known_values = [""] * num_pvs

    for secs, nanos, updates in grouped_timestamps:
        ts_epoch = secs + nanos / 1e9
        is_pre_range = (from_epoch is not None) and (ts_epoch < from_epoch)

        if is_pre_range and not include_initial:
            # Seed forward-fill state from the Archiver's initial pre-range sample
            if forward_fill:
                for pv_name, val_str in updates.items():
                    for col_idx in pv_to_indices.get(pv_name, []):
                        last_known_values[col_idx] = val_str
            continue

        if forward_fill:
            for pv_name, val_str in updates.items():
                for col_idx in pv_to_indices.get(pv_name, []):
                    last_known_values[col_idx] = val_str
            row_cells = list(last_known_values)
        else:
            row_cells = [""] * num_pvs
            for pv_name, val_str in updates.items():
                for col_idx in pv_to_indices.get(pv_name, []):
                    row_cells[col_idx] = val_str

        ts_str = format_camonitor_timestamp(secs, nanos)
        rows.append([ts_str] + row_cells)

    # Build PV column headers using custom --map first, then auto-abbreviating
    # remaining unmapped PVs if --map-key is active.
    pv_headers = build_pv_column_headers(
        pvs=pvs,
        custom_pv_map=custom_pv_map,
        abbreviate=abbreviate
    )

    headers = ["time"] + pv_headers

    # pylint: disable= consider-using-with
    out_fp = open(output_file, "w", encoding="utf-8", newline="") if output_file else sys.stdout
    try:
        if csv_mode:
            writer = csv.writer(out_fp, delimiter=";", lineterminator="\n")
            writer.writerow(headers)
            writer.writerows(rows)
        else:
            num_cols = len(headers)
            col_widths = [len(h) for h in headers]
            for row in rows:
                for i in range(num_cols):
                    if len(row[i]) > col_widths[i]:
                        col_widths[i] = len(row[i])

            header_line = " | ".join(headers[i].ljust(col_widths[i]) for i in range(num_cols))
            sep_line = "-+-".join("-" * col_widths[i] for i in range(num_cols))
            out_fp.write(f"{header_line}\n")
            out_fp.write(f"{sep_line}\n")

            for row in rows:
                row_line = " | ".join(row[i].ljust(col_widths[i]) for i in range(num_cols))
                out_fp.write(f"{row_line}\n")

            if abbreviate:
                out_fp.write("\nMap Keys (PV Columns):\n")
                key_width = max((len(h) for h in pv_headers), default=3)
                for hdr, pv_name in zip(pv_headers, pvs):
                    out_fp.write(f"  {hdr:<{key_width}} = {pv_name}\n")

                if used_abbrevs:
                    out_fp.write("\nMap Keys (Status / Severity):\n")
                    abbr_width = max(len(k) for k in used_abbrevs)
                    for code, desc in sorted(used_abbrevs.items()):
                        out_fp.write(f"  {code:<{abbr_width}} = {desc}\n")
    finally:
        if output_file:
            out_fp.close()


def main():
    """main."""
    # pylint: disable= too-many-statements
    # pylint: disable= too-many-branches
    args = parse_arguments()

    if args.make_config:
        config_payload = build_config_payload(args.config_arg)
        config_json = json.dumps(config_payload, indent=2) + "\n"
        if args.verbose or args.dry_run:
            print(f"Command          : {args.command}", file=sys.stderr)
            print(f"Config Argument  : {args.config_arg}", file=sys.stderr)
            print(f"Config File      : {CONFIG_FILE_PATH}", file=sys.stderr)
            print(f"Config Content   :\n{config_json.rstrip()}", file=sys.stderr)
        if args.dry_run:
            print("Dry run enabled. Exiting without writing config file.", file=sys.stderr)
            sys.exit(0)
        try:
            with open(CONFIG_FILE_PATH, "w", encoding="utf-8") as fp:
                fp.write(config_json)
        except OSError as e:
            print(
                f"Error: Failed to write configuration file '{CONFIG_FILE_PATH}': {e}",
                file=sys.stderr,
            )
            sys.exit(1)
        if args.verbose:
            print(f"Success: Configuration written to '{CONFIG_FILE_PATH}'.", file=sys.stderr)
        sys.exit(0)

    data_url = build_data_url(
        base_url=args.base_url,
        pvs=args.pvs,
        from_date=args.from_date,
        to_date=args.to_date
    )

    if args.verbose or args.dry_run:
        print(f"Base URL         : {args.base_url.rstrip('/')}", file=sys.stderr)
        print(f"Command          : {args.command}", file=sys.stderr)
        if args.find:
            print(f"Regexes ({len(args.pvs)})      : {' '.join(args.pvs)}", file=sys.stderr)
        else:
            print(f"PVs ({len(args.pvs)})          : {' '.join(args.pvs)}", file=sys.stderr)
        if not (args.check or args.metadata or args.find):
            print(f"From Date        : {args.from_date}", file=sys.stderr)
            print(f"To Date          : {args.to_date}", file=sys.stderr)
        if args.check:
            fmt_desc = "check PV existence"
        elif args.find:
            fmt_desc = "find PVs (raw JSON)" if args.json else "find PVs (human-readable)"
        elif args.metadata:
            if args.json:
                fmt_desc = "metadata (raw JSON)"
            elif args.table:
                opts = []
                if args.custom_maps:
                    opts.append("custom-map")
                if args.map_key:
                    opts.append("map-key")
                opt_str = f" ({', '.join(opts)})" if opts else ""
                fmt_desc = f"metadata table{opt_str}"
            elif args.csv:
                opt_str = " (custom-map)" if args.custom_maps else ""
                fmt_desc = f"metadata CSV{opt_str}"
            else:
                fmt_desc = "metadata (human-readable)"
        elif args.json:
            fmt_desc = "raw JSON"
        elif args.table:
            opts = ["forward-fill" if args.forward_fill else "sparse"]
            if args.custom_maps:
                opts.append("custom-map")
            if args.map_key:
                opts.append("map-key")
            fmt_desc = f"table ({', '.join(opts)})"
        elif args.csv:
            opts = ["forward-fill" if args.forward_fill else "sparse"]
            if args.custom_maps:
                opts.append("custom-map")
            fmt_desc = f"CSV ({', '.join(opts)})"
        else:
            fmt_desc = "camonitor"
        print(f"Output Format    : {fmt_desc}", file=sys.stderr)
        if args.find:
            for pattern in args.pvs:
                print(f"Find URL         : "
                      f"{build_find_url(args.base_url, pattern)}",
                      file=sys.stderr)
        elif not (args.check or args.metadata):
            print(f"Data URL         : {data_url}", file=sys.stderr)
        if not args.json and not args.find:
            for pv in args.pvs:
                print(f"Metadata URL     : "
                      f"{build_metadata_url(args.base_url, pv)}",
                      file=sys.stderr)
        print(f"Output Target    : {args.output or 'stdout'}", file=sys.stderr)

    if args.dry_run:
        print("Dry run enabled. Exiting without downloading.", file=sys.stderr)
        sys.exit(0)

    check_server_reachable(args.base_url, verbose=args.verbose)

    if args.check:
        all_ok = process_check_pvs(
            base_url=args.base_url,
            pvs=args.pvs,
            output_file=args.output,
            verbose=args.verbose
        )
        if not all_ok:
            sys.exit(1)
    elif args.find:
        any_found = process_find_pvs(
            base_url=args.base_url,
            patterns=args.pvs,
            output_file=args.output,
            json_mode=args.json,
            verbose=args.verbose
        )
        if not any_found:
            sys.exit(1)
    elif args.metadata:
        all_ok = process_metadata_output(
            base_url=args.base_url,
            pvs=args.pvs,
            output_file=args.output,
            json_mode=args.json,
            table_mode=args.table,
            csv_mode=args.csv,
            map_key=args.map_key,
            custom_pv_map=args.custom_pv_map,
            verbose=args.verbose
        )
        if not all_ok:
            sys.exit(1)
    elif args.json:
        download_raw_stream(
            url=data_url,
            output_file=args.output,
            verbose=args.verbose
        )
    elif args.table or args.csv:
        process_tabular_output(
            base_url=args.base_url,
            data_url=data_url,
            pvs=args.pvs,
            output_file=args.output,
            from_epoch=args.from_epoch,
            include_initial=args.include_initial,
            forward_fill=args.forward_fill,
            csv_mode=args.csv,
            map_key=args.map_key,
            custom_pv_map=args.custom_pv_map,
            custom_status_map=args.custom_status_map,
            custom_severity_map=args.custom_severity_map,
            custom_disc_abbrev=args.custom_disc_abbrev,
            verbose=args.verbose
        )
    else:
        process_camonitor_output(
            base_url=args.base_url,
            data_url=data_url,
            output_file=args.output,
            from_epoch=args.from_epoch,
            include_initial=args.include_initial,
            verbose=args.verbose
        )

    if args.verbose:
        target_desc = f"'{args.output}'" if args.output else "stdout"
        print(f"Success: Archiver data written to {target_desc}.", file=sys.stderr)

if __name__ == "__main__":
    main()
