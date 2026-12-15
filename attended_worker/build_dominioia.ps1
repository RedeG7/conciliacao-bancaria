# Monta dominioia_agente.exe (Agente Dominio IA da sessao Windows de servico - gui_dominioia.py).
# O deploy (.github/workflows/deploy.yml, job build-nfgo-exe) roda isso num
# runner Windows a cada push na main; este script e pra build manual.
#
# Uso, a partir da RAIZ do repositorio, com o venv de attended_worker:
#   powershell -File attended_worker\build_dominioia.ps1
#
# Versao: no deploy, carimbar_versoes.py acrescenta ao VERSION_DOMINIOIA o
# numero de commits em attended_worker/ - qualquer mudanca vira versao nova e
# o agente se atualiza ao abrir. Subir o "1.1" a mao so para mudanca grande.

param([string]$Python = "$PSScriptRoot\.venv\Scripts\python.exe")

$versaoPath = Join-Path $PSScriptRoot "VERSION_DOMINIOIA"
$iconePath = Join-Path $PSScriptRoot "icon_hub.ico"
$logoPath = Join-Path $PSScriptRoot "icon_hub.png"

Remove-Item -Force (Join-Path $PSScriptRoot "dist\dominioia_agente.exe") -ErrorAction SilentlyContinue

# sem o SDK da Anthropic: a conversa com o Claude fica no servidor do Dominio IA
& $Python -m PyInstaller `
    --onefile --windowed --name dominioia_agente `
    --icon "$iconePath" `
    --distpath "$PSScriptRoot\dist" `
    --workpath "$PSScriptRoot\build_dominioia" `
    --specpath "$PSScriptRoot" `
    --paths "$PSScriptRoot" `
    --add-data "$versaoPath;." `
    --add-data "$iconePath;." `
    --add-data "$logoPath;." `
    --hidden-import truststore `
    --hidden-import PIL.ImageGrab `
    --hidden-import tela `
    --hidden-import dominioia_api `
    --hidden-import dominioia_inspecao `
    --hidden-import dominioia_roteiro `
    --collect-all pywinauto `
    "$PSScriptRoot\gui_dominioia.py"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Output "`nVersao embutida: $(Get-Content $versaoPath)"
