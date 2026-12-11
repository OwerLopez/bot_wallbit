param([string]$Python = '.venv\Scripts\python.exe')
$ErrorActionPreference = 'Stop'
Push-Location (Join-Path $PSScriptRoot '..')
try {
    $static = (Resolve-Path -LiteralPath 'piloto/static').Path + ':piloto/static'
    $app = @(
        '-m', 'PyInstaller', '--noconfirm', '--clean', '--onefile', '--name', 'Proofline',
        '--paths', '.', '--add-data', $static, '--collect-data', 'tzdata',
        '--collect-submodules', 'uvicorn', '--collect-submodules', 'keyring.backends', '--copy-metadata', 'keyring',
        '--specpath', 'build', '--workpath', 'build/app', '--distpath', 'dist/app', 'windows/launch.py'
    )
    & $Python @app
    if ($LASTEXITCODE -ne 0) { throw 'Falló la compilación de Proofline.' }
    $payload = (Resolve-Path -LiteralPath 'dist/app/Proofline.exe').Path + ':.'
    $installer = @(
        '-m', 'PyInstaller', '--noconfirm', '--clean', '--onefile', '--windowed', '--name', 'Proofline-Instalador',
        '--add-data', $payload, '--specpath', 'build', '--workpath', 'build/installer',
        '--distpath', 'dist', 'windows/install.py'
    )
    & $Python @installer
    if ($LASTEXITCODE -ne 0) { throw 'Falló la compilación del instalador.' }
    $asset = Get-Item -LiteralPath 'dist/Proofline-Instalador.exe'
    $hash = Get-FileHash -LiteralPath $asset.FullName -Algorithm SHA256
    "$($hash.Hash.ToLowerInvariant())  $($asset.Name)" | Set-Content -LiteralPath 'dist/Proofline-Instalador.sha256' -Encoding ascii
    Write-Output $asset.FullName
} finally {
    Pop-Location
}
