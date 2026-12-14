$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent $PSScriptRoot)
if (-not (Get-Command node -ErrorAction SilentlyContinue)) { throw 'Instale Node.js >=20' }
$major = [int]((node --version).TrimStart('v').Split('.')[0])
if ($major -lt 20) { throw 'Node.js >=20 necessario' }
python -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw 'Falha instalacao Pillow' }
python tools/post.py init
if ($LASTEXITCODE -ne 0) { throw 'Python 3.10+ necessario' }
npm install -g ihateposting@1.1.1
if ($LASTEXITCODE -ne 0) { throw 'Falha instalacao CLI' }
ihateposting --help
Write-Host 'Siga README para OAuth e skill oficial. Nenhuma publicacao foi criada.'
