#!/bin/bash

ME=$(readlink -f "$0")
MYDIR=$(dirname "$ME")

cd "$MYDIR/.." || exit 1
DESTHOST=goetzpf,archiver-get@frs.sourceforge.net
DESTPATH=/home/frs/project/a/ar/archiver-get
scp dist/*.tar.gz $DESTHOST:$DESTPATH
scp dist/*.whl $DESTHOST:$DESTPATH
scp README.rst $DESTHOST:$DESTPATH
