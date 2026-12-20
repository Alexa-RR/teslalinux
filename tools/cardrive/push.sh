#!/bin/sh
# teslalinux: put cardrive on a test machine (a Pi or the Debian VM) over ssh.
#
#   tools/cardrive/push.sh HOST [DIR]       DIR on HOST, default cardrive (in the login's home)
#
# Copies cardrive and grok's car host link, and the MCP SDK (tools/mcpsdk, from its lock) into
# DIR/lib/python unless the machine's dist already has it in /opt/teslalinux/lib/python, or DIR has
# it from the same lock. The machine needs python3-websockets and ffmpeg (both in the dist's
# packages) and network access for the SDK's first download.
# Then:  ssh HOST DIR/cardrive.py screen      or, for an agent:  ssh HOST DIR/cardrive.py mcp
set -eu
[ $# -ge 1 ] || { sed -n '2,12p' "$0"; exit 2; }
HOST=$1
DIR=${2:-cardrive}
ROOT=$(cd "$(dirname "$0")/../.." && pwd)

ssh "$HOST" "mkdir -p '$DIR/mcpsdk'"
scp -q "$ROOT"/tools/cardrive/*.py "$ROOT/services/grok/carlink.py" "$HOST:$DIR/"
scp -q "$ROOT/tools/mcpsdk/vendor.py" "$ROOT/tools/mcpsdk/wheels.lock" "$HOST:$DIR/mcpsdk/"
ssh "$HOST" "cd '$DIR' && chmod +x cardrive.py && rm -f test_*.py &&
  if [ -d /opt/teslalinux/lib/python/mcp ] && cmp -s mcpsdk/wheels.lock /opt/teslalinux/lib/python/LOCK; then
    rm -rf lib/python; echo 'cardrive: MCP SDK from the dist'
  elif cmp -s mcpsdk/wheels.lock lib/python/LOCK 2>/dev/null; then
    echo 'cardrive: MCP SDK up to date'
  else
    python3 mcpsdk/vendor.py lib/python --lock mcpsdk/wheels.lock
  fi"
echo "cardrive: on $HOST in $DIR (ssh $HOST $DIR/cardrive.py screen)"
