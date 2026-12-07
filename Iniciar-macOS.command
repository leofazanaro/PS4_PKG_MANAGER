#!/bin/bash
# PKG Manager - inicia no macOS (duplo clique no Finder)
cd "$(dirname "$0")" || exit 1

if ! command -v python3 >/dev/null 2>&1 || ! python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' 2>/dev/null; then
  echo
  echo "  O Python 3 não foi encontrado."
  echo "  Instale em https://www.python.org/downloads/ e abra este arquivo de novo."
  echo
  open "https://www.python.org/downloads/"
  read -r -p "Aperte Enter para fechar..."
  exit 1
fi

python3 pkgman.py --open "$@" || read -r -p "Aperte Enter para fechar..."
