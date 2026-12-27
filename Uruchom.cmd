@echo off
rem Lighting Director: sam symulator, bez lamp. Za pierwszym razem przygotowuje potrzebne biblioteki.
cd /d "%~dp0"
if exist .venv\Scripts\python.exe goto start
rem Najpierw Python 3.13, bo na nim program byl sprawdzany; potem najnowszy, jaki jest.
set "PY=python"
py -3 -c "" >nul 2>nul && set "PY=py -3"
py -3.13 -c "" >nul 2>nul && set "PY=py -3.13"
%PY% -c "import sys; sys.exit(sys.version_info < (3, 12))" 2>nul
if errorlevel 1 (
  echo Potrzebny jest Python 3.12 lub nowszy ze strony https://www.python.org/downloads/
  echo Przy instalacji zaznacz "Add python.exe to PATH", a potem uruchom ten plik jeszcze raz.
  pause
  exit /b 1
)
echo Przygotowuje program. To potrwa chwile i dzieje sie tylko raz.
%PY% -m venv .venv
if errorlevel 1 goto zle
.venv\Scripts\python.exe -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto zle
:start
.venv\Scripts\python.exe -m lightshow.start %*
exit /b
:zle
echo Nie udalo sie przygotowac programu. Sprawdz internet i uruchom ten plik jeszcze raz.
rmdir /s /q .venv 2>nul
pause
exit /b 1
