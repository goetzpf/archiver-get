#!/bin/bash

ME=$(readlink -f "$0")
MYDIR=$(dirname "$ME")

DOCDIR=$(readlink -e "$MYDIR/../doc")

if [ -z "$DOCDIR" ]; then
    echo "error, directory 'doc' not found"
    exit 1
fi

PYDIR=$(readlink -e "$MYDIR/../src/archiver_get")

if [ -z "$PYDIR" ]; then
    echo "error, directory 'src/archiver_get' not found"
    exit 1
fi

cd "$DOCDIR" || exit

make clean -s
make html

if [ -d "$PYDIR/doc" ]; then
    rm -rf "$PYDIR/doc"
fi

mkdir -p "$PYDIR/doc"

cp -a "$MYDIR/../README.rst" "$PYDIR/doc"
cp -a "$MYDIR/../LICENSE" "$PYDIR/doc"

mkdir -p "$PYDIR/doc/rst"
cp -a *.rst "$PYDIR/doc/rst"
shopt -s nullglob
png_files=(*.png)
if [ ${#png_files[@]} -gt 0 ]; then
    cp -a *.png "$PYDIR/doc/rst"
fi
shopt -u nullglob

mkdir -p "$PYDIR/doc/html"
cp -a _build/html/* "$PYDIR/doc/html"
