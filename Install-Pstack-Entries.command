#!/bin/zsh
set -eu
cd "${0:A:h}"
python3 -I -B tools/install.py install pstack "$@"
python3 -I -B tools/install.py doctor pstack "$@"
