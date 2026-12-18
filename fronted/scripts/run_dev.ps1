# One command for local development on a USB-connected Android phone.
#   cd fronted; .\scripts\run_dev.ps1
# Forwards the phone's 127.0.0.1:8000 to the API running on this PC, then starts the app.
$ErrorActionPreference = 'Stop'
if (-not (Test-Path 'config/dev.json')) {
  throw 'config/dev.json not found. Copy config/dev.example.json to config/dev.json and fill it in.'
}
adb reverse tcp:8000 tcp:8000
flutter run --dart-define-from-file=config/dev.json @args
