#!/bin/zsh
set -eu
cd "${0:A:h}"
for py in "${LEX_PYTHON:-}" "${VIRTUAL_ENV:-/nonexistent}/bin/python3" "$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/bin/python3" /opt/homebrew/bin/python3 /usr/local/bin/python3 /Library/Frameworks/Python.framework/Versions/Current/bin/python3 "$(command -v python3 || true)"; do
  if [[ -x "$py" ]] && "$py" -E -s -B -c 'import sys;sys.exit(sys.version_info < (3,11))' 2>/dev/null; then
    if [[ "${1:-}" == --stop ]] || "$py" -E -s -B -c 'import docx, lxml, pypdf' 2>/dev/null; then
      exec "$py" -E -s -B install.py "$@"
    fi
  fi
done
echo "请使用 Python 3.11 或更新版本，在持久虚拟环境中安装 requirements.txt 所列依赖。详见 README。"
exit 1
