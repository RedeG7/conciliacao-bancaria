# Monta obrigacoes_agente.exe (Agente de Obrigacoes - pasta monitorada da
# Gestao de Obrigacoes do Hub - gui_obrigacoes.py). O deploy
# (.github/workflows/deploy.yml, job build-nfgo-exe) roda isso num runner
# Windows a cada push na main; este script e pra build manual.
#
# LEMBRETE: mudou obrigacoes_agente.py/gui_obrigacoes.py de forma que o
# agente deve receber -> sobe attended_worker\VERSION_OBRIGACOES.

param([string]$Python = "$PSScriptRoot\.venv\Scripts\python.exe")

$versaoPath = Join-Path $PSScriptRoot "VERSION_OBRIGACOES"
$iconePath = Join-Path $PSScriptRoot "icon_hub.ico"
$logoPath = Join-Path $PSScriptRoot "icon_hub.png"

Remove-Item -Force (Join-Path $PSScriptRoot "dist\obrigacoes_agente.exe") -ErrorAction SilentlyContinue

& $Python -m PyInstaller `
    --onefile --windowed --name obrigacoes_agente `
    --icon "$iconePath" `
    --distpath "$PSScriptRoot\dist" `
    --workpath "$PSScriptRoot\build_obrigacoes" `
    --specpath "$PSScriptRoot" `
    --paths "$PSScriptRoot" `
    --add-data "$versaoPath;." `
    --add-data "$iconePath;." `
    --add-data "$logoPath;." `
    --hidden-import obrigacoes_agente `
    "$PSScriptRoot\gui_obrigacoes.py"

if ($LASTEXITCODE -ne 0) { throw "PyInstaller falhou" }
