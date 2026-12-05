$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

Write-Host "Building PricePulse AI React frontend..." -ForegroundColor Cyan
Push-Location ".\frontend"
npm run build
Pop-Location

Write-Host "Starting integrated PricePulse AI (FastAPI + WebSocket + React UI) at http://localhost:8000 ..." -ForegroundColor Green
.\.venv\Scripts\python.exe -m uvicorn api.main:app --host 127.0.0.1 --port 8000
