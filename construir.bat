@echo off
rem Crea el instalador de ATLAS-MASTER. Doble clic y esperar (10 a 20 minutos la primera vez).
rem Todo lo que pasa queda en construir.log, en esta misma carpeta.
setlocal EnableExtensions
cd /d "%~dp0"
set "LOG=%~dp0construir.log"
echo ATLAS-MASTER: construccion %date% %time% > "%LOG%"
echo Carpeta: %CD% >> "%LOG%"

echo.
echo  ATLAS-MASTER - crear el instalador
echo  ----------------------------------
echo  No cierres esta ventana hasta que diga Listo o Algo fallo.
echo.

echo %CD% | find /i "OneDrive" >nul && (
  echo  Aviso: esta carpeta esta dentro de OneDrive. Si falla, muevela a C:\proyectos
  echo.
)

rem ---------- 1. Python 3.13 (pywebview todavia no es estable en 3.14) ----------
echo [1/5] Buscando Python 3.13...
set "PYEXE="
if defined PY set "PYEXE=%PY%"
if not defined PYEXE call :buscar_python
if not defined PYEXE (
  echo       No esta instalado. Instalando Python 3.13 con winget...
  winget install -e --id Python.Python.3.13 --scope user --silent --accept-package-agreements --accept-source-agreements >> "%LOG%" 2>&1
  call :buscar_python
)
if not defined PYEXE (
  echo.
  echo  No pude instalar Python 3.13. Instalalo desde python.org ^(marca "Add python.exe to PATH"^)
  echo  y vuelve a ejecutar este archivo.
  goto :error
)
echo       Usando: %PYEXE%
echo Python: %PYEXE% >> "%LOG%"

rem ---------- 2. Inno Setup 6 ----------
echo [2/5] Buscando Inno Setup 6...
call :buscar_iscc
if not defined ISCC (
  echo       No esta instalado. Instalando Inno Setup con winget...
  winget install -e --id JRSoftware.InnoSetup --silent --accept-package-agreements --accept-source-agreements >> "%LOG%" 2>&1
  call :buscar_iscc
)
if not defined ISCC (
  echo.
  echo  No pude instalar Inno Setup 6. Instalalo desde https://jrsoftware.org/isdl.php
  echo  y vuelve a ejecutar este archivo.
  goto :error
)
echo Inno Setup: %ISCC% >> "%LOG%"

rem ---------- 3. Entorno y dependencias ----------
echo [3/5] Preparando el entorno de Python ^(tarda unos minutos^)...
if exist .venv rmdir /s /q .venv
%PYEXE% -m venv .venv >> "%LOG%" 2>&1 || goto :error
set "VPY=%CD%\.venv\Scripts\python.exe"
"%VPY%" -m pip install --upgrade pip >> "%LOG%" 2>&1 || goto :error
"%VPY%" -m pip install -r requirements.txt -r requirements-construir.txt >> "%LOG%" 2>&1 || goto :error
set "VER="
for /f "usebackq delims=" %%v in (`"%VPY%" -c "from version import VERSION; print(VERSION)"`) do set "VER=%%v"
if not defined VER goto :error
echo Version: %VER% >> "%LOG%"
echo       Version %VER%

rem ---------- 4. Empaquetar ----------
echo [4/5] Generando el manual y empaquetando la app...
"%VPY%" herramientas\manuales.py >> "%LOG%" 2>&1 || goto :error
if exist build rmdir /s /q build
if exist dist rmdir /s /q dist
"%VPY%" -m PyInstaller --noconfirm --clean atlas_master.spec >> "%LOG%" 2>&1 || goto :error
if not exist "dist\AtlasMaster\AtlasMaster.exe" (
  echo PyInstaller termino pero no aparecio dist\AtlasMaster\AtlasMaster.exe >> "%LOG%"
  goto :error
)

rem ---------- 5. Instalador ----------
echo [5/5] Creando el instalador...
if not exist salida mkdir salida
"%ISCC%" /DAppVersion=%VER% instalador.iss >> "%LOG%" 2>&1 || goto :error

echo.
echo  Listo. El instalador AtlasMaster-Instalador-%VER%.exe esta en la carpeta salida.
echo Listo >> "%LOG%"
start "" explorer "%CD%\salida"
goto :fin

:buscar_python
rem "if not defined" se evalua en cada vuelta; %VAR% dentro de un for no.
for %%V in (3.13 3.12) do (
  if not defined PYEXE py -%%V -c "import sys" >nul 2>nul && set "PYEXE=py -%%V"
)
for %%P in ("%LocalAppData%\Programs\Python\Python313\python.exe" "%LocalAppData%\Programs\Python\Python312\python.exe" "%ProgramFiles%\Python313\python.exe" "%ProgramFiles%\Python312\python.exe") do (
  if not defined PYEXE if exist %%P set PYEXE=%%P
)
exit /b 0

:buscar_iscc
set "ISCC="
for %%P in ("%LocalAppData%\Programs\Inno Setup 6\ISCC.exe" "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" "%ProgramFiles%\Inno Setup 6\ISCC.exe") do (
  if not defined ISCC if exist %%P set "ISCC=%%~P"
)
if not defined ISCC for /f "delims=" %%W in ('where iscc 2^>nul') do if not defined ISCC set "ISCC=%%W"
exit /b 0

:error
echo.
echo  Algo fallo. Estas son las ultimas lineas del registro:
echo  -----------------------------------------------------
powershell -NoProfile -Command "Get-Content -LiteralPath '%LOG%' -Tail 25"
echo  -----------------------------------------------------
echo  El registro completo esta en construir.log. Enviaselo a Claude.
:fin
echo.
pause
