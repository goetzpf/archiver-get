#!/bin/bash

set -e

ME=$(readlink -f "$0")
MYDIR=$(dirname "$ME")

cd "$MYDIR"

twine upload ../dist/*.tar.gz ../dist/*.whl

# Note: install the package with:
# pip install archiver-get
