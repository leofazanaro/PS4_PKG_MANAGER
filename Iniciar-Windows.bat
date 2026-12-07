@echo off
rem PKG Manager - inicia no Windows (duplo clique)
chcp 65001 >nul
cd /d "%~dp0"
title PKG Manager

call :find_python
if defined PY goto run

echo.
echo  O PKG Manager precisa do Python 3.8 ou mais novo, que nao foi encontrado.
echo.
where winget >nul 2>nul
if errorlevel 1 goto manual

choice /C SN /N /M " Instalar o Python agora? [S/N] "
if errorlevel 2 goto manual

echo.
echo  Instalando o Python (pode pedir permissao do Windows)...
winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
call :find_python
if defined PY goto run
echo.
echo  O Python foi instalado. Feche esta janela e abra o Iniciar-Windows.bat de novo.
pause
exit /b 0

:manual
echo.
echo  Instale pelo site que vai abrir agora. Na instalacao, marque
echo  "Add python.exe to PATH" e depois abra este arquivo de novo.
echo.
start "" "https://www.python.org/downloads/windows/"
pause
exit /b 1

:run
%PY% pkgman.py --open %*
if errorlevel 1 pause
exit /b

rem Procura um Python 3.8+ que funcione (o atalho "python" da Microsoft Store nao conta).
rem Tambem olha onde o winget acabou de instalar, porque o PATH desta janela ainda e o antigo.
:find_python
set "PY="
set "CHECK=import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)"
py -3 -c "%CHECK%" >nul 2>nul && set "PY=py -3" && exit /b
python -c "%CHECK%" >nul 2>nul && set "PY=python" && exit /b
set "CAND=%LOCALAPPDATA%\Programs\Python\Launcher\py.exe"
if exist "%CAND%" "%CAND%" -3 -c "%CHECK%" >nul 2>nul && set PY="%CAND%" -3 && exit /b
set "CAND=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if exist "%CAND%" "%CAND%" -c "%CHECK%" >nul 2>nul && set PY="%CAND%" && exit /b
exit /b
