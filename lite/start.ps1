param()

$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot

# Streamlit writes a machine-id file under ~/.streamlit. In this Windows
# environment that user-home write is denied, which breaks session messages.
# Keep Streamlit's home inside the project so it is always writable.
$homeDir = Join-Path $PSScriptRoot ".home"
New-Item -ItemType Directory -Path (Join-Path $homeDir ".streamlit") -Force | Out-Null
$env:USERPROFILE = $homeDir
$env:HOME = $homeDir

if (-not (Test-Path ".venv")) {
    uv sync --python 3.12
}

& .\.venv\Scripts\python.exe -m streamlit run app.py
