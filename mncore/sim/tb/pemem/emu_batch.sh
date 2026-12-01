#!/bin/bash
# emu_batch.sh <dir> [jobs]
#   For every <dir>/<id>.vsm: assemble with the official assemble3 (flat, no packer) and run the
#   official emulator gpfn3_package_main. Writes <id>.asm, <id>.arc (assembler exit code),
#   <id>.aerr, <id>.dmp (emulator 'd get' dump), <id>.erc (emulator exit code), <id>.eout.
#   The binaries are only called, never copied (contract section 9).
set -u
# the official tools: $MNCORE_EMUENV, else the first of the default places (docs/tools.md)
E=${MNCORE_EMUENV:-}; E=${E/#\~/$HOME}
if [ -z "$E" ]; then
  for d in "$HOME"/mncore/judge/judge-py/mncore2_emuenv "$HOME"/*/mncore/judge/judge-py/mncore2_emuenv; do
    if [ -x "$d/assemble3" ]; then E=$d; break; fi
  done
fi
[ -x "$E/assemble3" ] || { echo "official tools not found ($E): set MNCORE_EMUENV (docs/tools.md)" >&2; exit 2; }
cd "$1" || exit 1
JOBS=${2:-8}
one() {
  b=${1%.vsm}
  tr -d '\r' < "$1" > "$b.lf"
  "$E/assemble3" --instruction-mode flat --disable-packer "$b.lf" > "$b.asm" 2> "$b.aerr"
  echo $? > "$b.arc"
  rm -f "$b.dmp"
  if [ "$(cat "$b.arc")" = 0 ]; then
    "$E/gpfn3_package_main" -i "$b.asm" -d "$b.dmp" > "$b.eout" 2>&1
    echo $? > "$b.erc"
  fi
}
export -f one
export E
ls *.vsm | xargs -P "$JOBS" -I{} bash -c 'one "$@"' _ {}
