#!/bin/bash

# abort on errors:
set -eu

SCRIPT_FULL_NAME=$(readlink -e "$0")
MYDIR=$(dirname "$SCRIPT_FULL_NAME")

if ! cd "$MYDIR/.."; then
    echo "cd $MYDIR/.. failed" >&2
    exit 1
fi

if [ "$#" -lt 1 ] || [ "$1" = "-h" ] || [ "$1" = "--help" ]; then
    echo "usage: $(basename "$0") <version-string> [since-rev]"
    echo "patches the version strings and changelogs in all parts of the project"
    exit 0
fi

VERSION="$1"

# 1. Patch #VERSION# markers in Python modules and Sphinx configs
PY_FILES=$(find src/archiver_get -name '*.py')
for f in $PY_FILES doc/conf.py; do
    if [ -f "$f" ]; then
        sed -i -e "s/\"[^\"]\+\" \+\(#VERSION#\)/\"$VERSION\" \1/" "$f"
        sed -i -e "s/'[^']\+' \+\(#VERSION#\)/'$VERSION' \1/" "$f"
    fi
done

# 2. Patch version in pyproject.toml (within [project] section)
sed -i -e "/^\[project\]/,/^\[/ s/^version[[:space:]]*=.*/version = \"$VERSION\"/" pyproject.toml

# 3. Record the version bump as an mq patch or standard commit
git commit -a -m "The version was changed to $VERSION."
