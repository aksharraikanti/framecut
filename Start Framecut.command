#!/bin/zsh
set -e
cd "${0:A:h}"
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
if ! command -v node >/dev/null && [[ -s "$HOME/.nvm/nvm.sh" ]]; then
  source "$HOME/.nvm/nvm.sh"
fi
[[ -x .venv/bin/python ]] || { echo "Run setup from README.md first."; exit 1; }
exec .venv/bin/python -m framecut
