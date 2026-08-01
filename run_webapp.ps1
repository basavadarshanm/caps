# PowerShell script to run the Energy Grid Management web application

Write-Host "🚀 Starting AI-Powered Energy Grid Management System..." -ForegroundColor Green
Write-Host ""

# Check if in correct directory
if (-not (Test-Path "web_app")) {
    Write-Host "❌ Error: Please run this script from the project root directory" -ForegroundColor Red
    exit 1
}

# Check if Python is installed
try {
    $pythonVersion = python --version 2>&1
    Write-Host "✓ Python found: $pythonVersion" -ForegroundColor Green
} catch {
    Write-Host "❌ Error: Python not found. Please install Python 3.8 or higher" -ForegroundColor Red
    exit 1
}

# Check if required packages are installed
Write-Host ""
Write-Host "Checking dependencies..." -ForegroundColor Yellow

try {
    python -c "import fastapi, uvicorn, pandas, numpy" 2>&1 | Out-Null
    Write-Host "✓ All dependencies installed" -ForegroundColor Green
} catch {
    Write-Host "⚠ Some dependencies missing. Installing..." -ForegroundColor Yellow
    pip install -r requirements.txt
}

Write-Host ""
Write-Host "Starting web server..." -ForegroundColor Cyan
Write-Host "Dashboard will be available at: http://localhost:8000" -ForegroundColor Green
Write-Host "Press Ctrl+C to stop the server" -ForegroundColor Yellow
Write-Host ""

# Start the server
Set-Location "web_app/backend"
python main.py
