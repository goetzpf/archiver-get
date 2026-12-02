#!/bin/bash

SCRIPT_FULL_NAME=$(readlink -e "$0")
MYDIR=$(dirname "$SCRIPT_FULL_NAME")
MYNAME=$(basename "$SCRIPT_FULL_NAME")

if ! cd "$MYDIR/.."; then
    echo "cd $MYDIR/.. failed"
    exit 1
fi

if [ ! -e src/archiver_get/doc/html/index.html ]; then
    echo "Error, you must run doc-rebuild.sh first !"
    exit 1
fi

# Note: module "build" for python must be installed for the following line.
# On Fedora and Debian this package is named "python3-build".
if ! python -m build; then
    echo "maybe python3-build is not installed ?"
fi
