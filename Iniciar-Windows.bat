@echo off
rem PKG Manager - inicia no Windows (duplo clique)
chcp 65001 >nul
cd /d "%~dp0"
title PKG Manager

set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY (
  where python >nul 2>nul && python -c "import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)" >nul 2>nul && set "PY=python"
)
if not defined PY (
  echo.
  echo  O Python 3 nao foi encontrado.
  echo  Instale em https://www.python.org/downloads/ marcando "Add python.exe to PATH"
  echo  e depois abra este arquivo de novo.
  echo.
  start "" "https://www.python.org/downloads/"
  pause
  exit /b 1
)

%PY% pkgman.py --open %*
if errorlevel 1 pause
