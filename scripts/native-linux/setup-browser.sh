#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
command -v uv >/dev/null || { echo 'Install uv first. See docs/browser.md.' >&2; exit 1; }
for binary in /usr/lib/chromium/chromium /usr/bin/chromedriver; do
    [[ -x "$binary" ]] || { echo "Missing $binary. Install the system chromium package." >&2; exit 1; }
done
browser=$(/usr/lib/chromium/chromium --version)
driver=$(/usr/bin/chromedriver --version)
printf '%s\n%s\n' "$browser" "$driver"
[[ "$browser" =~ ^Chromium\ ([0-9]+)\. ]] || exit 1
major=${BASH_REMATCH[1]}
[[ "$driver" == "ChromeDriver $major."* ]] || { echo 'Update Chromium and ChromeDriver together.' >&2; exit 1; }
umask 077
mkdir -p "$ROOT/data" "$ROOT/runtime"
exec 9>"$ROOT/data/.browser-setup.lock"
flock -n 9 || { echo 'Browser setup already running.' >&2; exit 1; }
PYTHON="$ROOT/runtime/browser/bin/python"
if [[ ! -x "$PYTHON" ]]; then
    uv venv --python python "$ROOT/runtime/browser"
fi
uv pip sync --python "$PYTHON" --require-hashes "$ROOT/scripts/native-linux/browser-requirements.txt"
"$PYTHON" -I -c 'import selenium; print("Selenium", selenium.__version__)'
echo 'Browser ready. Restart main chat to enable owner browsing.'
