#!/bin/sh
set -eu
location=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
exec python3 "$location/scripts/guest_menu.py"
