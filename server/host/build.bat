@echo off
cd /d %~dp0
if not exist classes mkdir classes
REM Generate the per-host compile list here (paths relative to host/), NOT
REM sources.txt: that one is checked in for repo-root javac and would be
REM clobbered. Also keep this file ASCII-only: UTF-8 Chinese comments make
REM cmd (GBK codepage) swallow line breaks after certain multibyte chars.
dir /s /b src\*.java > sources.gen.txt
javac -encoding UTF-8 -cp "libs/*" -d classes @sources.gen.txt
if errorlevel 1 (echo BUILD FAILED) else (echo BUILD OK)
del sources.gen.txt
