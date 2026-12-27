#!/bin/zsh
set -eu
cd "${0:A:h}"
python3 -I -B tools/bootstrap.py "$@"
