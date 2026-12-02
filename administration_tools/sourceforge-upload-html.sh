#!/bin/bash

ME=$(readlink -f "$0")
MYDIR=$(dirname "$ME")

cd "$MYDIR/../doc/_build" || exit
rsync -avP --delete -e ssh html/ goetzpf@web.sourceforge.net:/home/project-web/archiver-get/htdocs
