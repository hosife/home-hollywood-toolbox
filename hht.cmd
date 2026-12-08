@echo off
rem Runs hht.py with the first Python it finds. Set HHT_PYTHON to force one
rem (for example ComfyUI portable's python_embeded\python.exe).
setlocal
if defined HHT_PYTHON ( "%HHT_PYTHON%" "%~dp0hht.py" %* & exit /b %errorlevel% )
where py >nul 2>nul && ( py -3 "%~dp0hht.py" %* & exit /b %errorlevel% )
where python >nul 2>nul && ( python "%~dp0hht.py" %* & exit /b %errorlevel% )
echo Python 3 not found. Install it from python.org, or set HHT_PYTHON to ComfyUI's python.exe.
exit /b 1
