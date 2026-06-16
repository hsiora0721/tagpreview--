@echo off
cd /d "%~dp0"
python tagpreview_importer_gui.py
if errorlevel 1 pause
