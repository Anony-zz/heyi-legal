#!/bin/zsh
set -eu
cd "${0:A:h}"
for py in "$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/bin/python3" /opt/homebrew/bin/python3 /usr/local/bin/python3 /Library/Frameworks/Python.framework/Versions/Current/bin/python3 "$(command -v python3 || true)"; do
  if [[ -x "$py" ]] && "$py" -c 'import sys;sys.exit(sys.version_info < (3,11))' 2>/dev/null; then
    exec "$py" -B install.py "$@"
  fi
done
echo "请安装 Python 3.11 或更新版本，然后重试。"
exit 1
