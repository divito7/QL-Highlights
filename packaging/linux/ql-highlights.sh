#!/bin/sh
# Starts QL Highlights (Linux). Needs Python 3.10 or newer, which most Linux versions include.
#   ./ql-highlights.sh                 start
#   ./ql-highlights.sh --install-menu  add QL Highlights to your application menu
HERE="$(dirname "$(readlink -f "$0")")"
if ! command -v python3 >/dev/null 2>&1; then
    msg="QL Highlights needs Python 3 (3.10 or newer). Install the python3 package, then start it again."
    echo "$msg" >&2
    command -v zenity >/dev/null 2>&1 && zenity --error --title="QL Highlights" --text="$msg"
    exit 1
fi
exec python3 "$HERE/ql-highlights.py" "$@"
