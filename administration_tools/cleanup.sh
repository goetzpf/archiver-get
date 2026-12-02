#!/bin/bash

SCRIPT_FULL_NAME=$(readlink -e "$0")
MYDIR=$(dirname "$SCRIPT_FULL_NAME")
MYNAME=$(basename "$SCRIPT_FULL_NAME")

if ! cd "$MYDIR/.."; then
    echo "cd $MYDIR/.. failed"
    exit 1
fi

rm -rf dist
rm -rf src/archiver_get/doc
rm -rf src/*.egg-info
rm -rf _build build
