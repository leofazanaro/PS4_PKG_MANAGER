#!/bin/bash
# PKG Manager - inicia no macOS (duplo clique no Finder)
cd "$(dirname "$0")" || exit 1

PY_PKG_URL="https://www.python.org/ftp/python/3.12.8/python-3.12.8-macos11.pkg"

# Python 3.8+ que funcione. O /usr/bin/python3 do macOS só funciona depois de instalar as
# "Ferramentas de Linha de Comando"; antes disso ele abre um aviso e falha.
find_python() {
  for c in python3 /opt/homebrew/bin/python3 /usr/local/bin/python3 /Library/Frameworks/Python.framework/Versions/Current/bin/python3; do
    if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' >/dev/null 2>&1; then
      PY="$c"; return 0
    fi
  done
  return 1
}

pause_exit() { read -r -p "Aperte Enter para fechar..."; exit "$1"; }

if ! find_python; then
  echo
  echo "  O PKG Manager precisa do Python 3.8 ou mais novo, que não foi encontrado."
  echo
  read -r -p "  Instalar o Python agora? [s/N] " ans
  case "$ans" in
    [sS]*)
      if command -v brew >/dev/null 2>&1; then
        echo "  Instalando com o Homebrew..."
        brew install python || pause_exit 1
      else
        echo "  Baixando o instalador oficial do Python..."
        tmp="$(mktemp -d)/python.pkg"
        if curl -fL --progress-bar -o "$tmp" "$PY_PKG_URL"; then
          echo "  Siga o instalador que vai abrir. Quando terminar, volte aqui e aperte Enter."
          open -W "$tmp"
        else
          echo "  Não consegui baixar. Instale pelo site que vai abrir e depois abra este arquivo de novo."
          open "https://www.python.org/downloads/macos/"
          pause_exit 1
        fi
      fi
      find_python || { echo "  O Python ainda não foi encontrado. Abra este arquivo de novo depois de instalar."; pause_exit 1; }
      ;;
    *)
      echo "  Instale pelo site que vai abrir e depois abra este arquivo de novo."
      open "https://www.python.org/downloads/macos/"
      pause_exit 1
      ;;
  esac
fi

"$PY" pkgman.py --open "$@" || pause_exit 1
