#!/bin/bash

set -e

ME=$(readlink -f "$0")
MYDIR=$(dirname "$ME")

cd "$MYDIR"

if ! twine check --strict ../dist/*; then
    echo "twine found an error"
fi

twine upload --repository testpypi ../dist/*.tar.gz ../dist/*.whl

# Note: install the package from TestPyPI with:
# pip install --index-url https://test.pypi.org/simple/ --extra-index-url https://pypi.org/simple archiver-get
