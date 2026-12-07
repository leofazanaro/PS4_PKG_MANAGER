#!/bin/sh
# PKG Manager - inicia no Linux: ./iniciar-linux.sh
cd "$(dirname "$0")" || exit 1

has_python() {
  command -v python3 >/dev/null 2>&1 && python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' 2>/dev/null
}

if ! has_python; then
  echo
  echo "  O PKG Manager precisa do Python 3.8 ou mais novo, que não foi encontrado."
  if command -v apt-get >/dev/null 2>&1; then cmd="apt-get install -y python3"
  elif command -v dnf >/dev/null 2>&1; then cmd="dnf install -y python3"
  elif command -v pacman >/dev/null 2>&1; then cmd="pacman -S --noconfirm python"
  elif command -v zypper >/dev/null 2>&1; then cmd="zypper install -y python3"
  else cmd=""
  fi
  if [ -z "$cmd" ]; then
    echo "  Instale o pacote python3 pelo gerenciador de pacotes da sua distribuição e rode este script de novo."
    exit 1
  fi
  printf "  Instalar agora com \"sudo %s\"? [s/N] " "$cmd"
  read -r ans
  case "$ans" in
    [sS]*) sudo $cmd || exit 1 ;;
    *) echo "  Instale o python3 e rode este script de novo."; exit 1 ;;
  esac
  has_python || { echo "  O Python ainda não foi encontrado."; exit 1; }
fi

exec python3 pkgman.py --open "$@"
