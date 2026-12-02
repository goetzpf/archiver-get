#!/bin/bash

SCRIPT_FULL_NAME=$(readlink -e "$0")
MYDIR=$(dirname "$SCRIPT_FULL_NAME")
MYNAME=$(basename "$SCRIPT_FULL_NAME")

if ! cd "$MYDIR/.."; then
    echo "cd $MYDIR/.. failed" >&2
    exit 1
fi

PY_FILES=$(find src/archiver_get -name '*.py')

grep "[\"'][^\"']\+[\"'] \+\(#VERSION#\)" $PY_FILES | column -t -s := | column -t

grep -H -i '^version\|^release' doc/conf.py
grep -H -i '^version\|^release' pyproject.toml
