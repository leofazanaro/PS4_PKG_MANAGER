#!/bin/sh
# PKG Manager - inicia no Linux: ./iniciar-linux.sh
cd "$(dirname "$0")" || exit 1

if ! command -v python3 >/dev/null 2>&1 || ! python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' 2>/dev/null; then
  echo "O Python 3.8+ não foi encontrado. Instale com o gerenciador de pacotes (ex.: sudo apt install python3)."
  exit 1
fi

exec python3 pkgman.py --open "$@"
