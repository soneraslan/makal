[CmdletBinding()]
param(
    [switch]$SkipTests,
    [switch]$SmokeTest,
    [switch]$Start
)

$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $projectRoot

function Find-SupportedPython {
    $candidates = @(
        @{ Command = "py"; Arguments = @("-3.11") },
        @{ Command = "python"; Arguments = @() }
    )

    foreach ($candidate in $candidates) {
        $command = Get-Command $candidate.Command -ErrorAction SilentlyContinue
        if (-not $command) { continue }

        try {
            $version = & $candidate.Command @($candidate.Arguments) -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"
            if ($LASTEXITCODE -eq 0 -and [version]$version -ge [version]"3.10") {
                return $candidate
            }
        } catch {
            # Try the next launcher candidate.
        }
    }

    throw "Python 3.10 veya daha yenisi bulunamadi. Python'u https://www.python.org/downloads/windows/ adresinden kurup bu betigi yeniden calistirin."
}

$python = Find-SupportedPython
$venvPython = Join-Path $projectRoot ".venv\Scripts\python.exe"

if (-not (Test-Path $venvPython)) {
    Write-Host "Proje sanal ortami olusturuluyor..."
    & $python.Command @($python.Arguments) -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw "Sanal ortam olusturulamadi." }
}

Write-Host "Bagimliliklar yukleniyor..."
& $venvPython -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) { throw "pip guncellenemedi." }
& $venvPython -m pip install -r requirements-dev.txt
if ($LASTEXITCODE -ne 0) { throw "Bagimliliklar yuklenemedi." }

if (-not $SkipTests) {
    Write-Host "Python testleri calistiriliyor..."
    & $venvPython -m pytest tests -q
    if ($LASTEXITCODE -ne 0) { throw "Testler basarisiz oldu; uygulama baslatilmadi." }
}

if ($SmokeTest) {
    Write-Host "Cevrimdisi API duman testi calistiriliyor..."
    & $venvPython tools\smoke_api.py
    if ($LASTEXITCODE -ne 0) { throw "API duman testi basarisiz oldu; uygulama baslatilmadi." }
}

Write-Host "Kurulum tamamlandi. Uygulamayi baslatmak icin run_app.bat dosyasini calistirin."
if ($Start) {
    & (Join-Path $projectRoot "run_app.bat")
    exit $LASTEXITCODE
}
