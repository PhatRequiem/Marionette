#!/usr/bin/env bash
# Offline regression checks from any working directory.
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.."
umask 077
AGENT=runtime/agent/bin/python
if [[ ! -x "$AGENT" ]]; then
    echo 'Run ./scripts/native-linux/setup-agent.sh first.' >&2
    exit 1
fi

echo 'Checking launcher and Python syntax'
for script in scripts/native-linux/*.sh; do
    bash -n "$script"
done

# Discard inherited application paths, credentials and Python startup settings.
work="$(mktemp -d /tmp/marionette-verify.XXXXXXXX)"
trap 'rm -rf -- "$work"' EXIT
offline() {
    env -i PATH="$PATH" HOME="$work" TERM=dumb PYTHONDONTWRITEBYTECODE=1 \
        MARIONETTE_DATA_DIR="$work/data" MARIONETTE_SETUP_DATASHEET_PATH="$work/sheet.md" "$@"
}
offline "$AGENT" - <<'PY'
from pathlib import Path
import socket
import sys

print('Python', sys.version.split()[0])
for folder in ('src', 'scripts/native-linux', 'tests'):
    for source in sorted(Path(folder).rglob('*.py')):
        compile(source.read_bytes(), str(source), 'exec')

# unittest discovery silently skips subfolders without package initializers.
core = Path('tests/core')
for test in core.rglob('test*.py'):
    for package in test.parents:
        if package == core:
            break
        if not (package / '__init__.py').is_file():
            sys.exit(f'Missing {package}/__init__.py. Test discovery would skip {test}.')

try:
    with socket.socket() as tcp, socket.socket(socket.AF_UNIX) as local:
        tcp.bind(('127.0.0.1', 0))
        local.bind(str(Path.home() / 'check.sock'))
except OSError as error:
    sys.exit(f'The synthetic servers require loopback and Unix sockets: {error}')
PY

# Some tests exercise binary streams. Keep their real file descriptors and
# show simulated downloads and error traces only when a suite fails.
run_suite() {
    if ! offline "$1" -m unittest discover -s "$2" >"$work/suite.log" 2>&1; then
        cat "$work/suite.log" >&2
        return 1
    fi
    tail -n 3 "$work/suite.log"
}

echo 'Core suite including documentation, skills and 20 offline search cases'
run_suite "$AGENT" tests/core
if [[ -x runtime/discord/bin/python ]]; then
    echo 'Mocked Discord suite'
    run_suite runtime/discord/bin/python tests/discord
else
    echo 'SKIP mocked Discord suite (runtime/discord unavailable)'
fi
if [[ -x runtime/browser/bin/python ]]; then
    echo 'Browser environment and isolated driver imports'
    offline runtime/browser/bin/python -I -B -c 'import selenium; print("Selenium", selenium.__version__)'
    # Missing URL stops the real driver entry point before Chromium can start.
    result="$(offline runtime/browser/bin/python -E -s -B src/marionette/browser_driver.py <<<'{}')"
    if [[ "$result" != '{"error": "KeyError"}' ]]; then
        echo 'Unexpected response to an empty browser request.' >&2
        exit 1
    fi
else
    echo 'SKIP browser checks (runtime/browser unavailable)'
fi
echo 'Offline checks passed.'
