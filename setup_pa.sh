#!/bin/bash
# PythonAnywhere setup. Create the web app (Manual configuration) in the Web tab first.
set -e
cd "$(dirname "$0")"
WSGI="${WSGI:-/var/www/$(echo "$USER" | tr 'A-Z' 'a-z')_pythonanywhere_com_wsgi.py}"
[ -f "$WSGI" ] || { echo "Make the web app in the Web tab first, then run this again."; exit 1; }
read -rp "Pick a squad password: " PW
[ -n "$PW" ] || { echo "Password can't be empty."; exit 1; }
pip install --user -q -r requirements.txt
python3 import_csv.py import/matches.csv --commit
python3 - "$WSGI" "$PWD" "$PW" <<'PY'
import sys
wsgi, root, password = sys.argv[1:]
open(wsgi, "w").write(
    f"import sys\nsys.path.insert(0, {root!r})\nfrom app import create_app\n"
    f"application = create_app({root + '/data'!r}, {password!r})\n")
PY
echo "Done. Now press Reload in the Web tab."
