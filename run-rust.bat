@echo off
setlocal
cd /d "%~dp0"
if not exist "target\release\oneclick-ai-cover.exe" (
  echo Rust application has not been built.
  echo Install Rust from https://rustup.rs and run: cargo build --release
  pause
  exit /b 1
)
"target\release\oneclick-ai-cover.exe"
