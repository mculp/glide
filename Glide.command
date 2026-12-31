#!/bin/zsh -f
set -eu
cd "${0:A:h}"
umask 077
if [[ ! -x ./engine/Panel || ! -f ./engine/glide.dylib ]]; then
  ./build
fi
exec ./engine/Panel "$@"
