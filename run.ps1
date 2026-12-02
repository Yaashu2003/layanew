$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
New-Item -ItemType Directory -Force -Path "runtime" | Out-Null

if (-not $env:DS_ADAPTER) { $env:DS_ADAPTER = "auto" }

$buildDecisionCache = -not (Test-Path "data\decisions_cache.json")
if (-not $buildDecisionCache) {
    try {
        $cacheMeta = Get-Content "data\decisions_cache.json" -Raw | ConvertFrom-Json
        if ($env:DS_ADAPTER -ne "mock" -and $cacheMeta.meta.simulated) { $buildDecisionCache = $true }
    } catch { $buildDecisionCache = $true }
}
if ($buildDecisionCache) {
    python scripts\precompute.py
    if ($LASTEXITCODE -ne 0) { throw "Could not prepare the demo cache." }
}

$api = Start-Process -FilePath "python" `
    -ArgumentList @("-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000") `
    -WorkingDirectory $PSScriptRoot -WindowStyle Hidden -PassThru `
    -RedirectStandardOutput (Join-Path $PSScriptRoot "runtime\api.log") `
    -RedirectStandardError (Join-Path $PSScriptRoot "runtime\api-error.log")

try {
    $ready = $false
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        try {
            $health = Invoke-RestMethod -Uri "http://127.0.0.1:8000/health" -TimeoutSec 2
            if ($health.status -eq "ok") { $ready = $true; break }
        } catch { Start-Sleep -Milliseconds 500 }
    }
    if (-not $ready) {
        if (Test-Path "runtime\api-error.log") { Get-Content "runtime\api-error.log" -Tail 25 }
        throw "The API did not become ready on http://127.0.0.1:8000. See runtime\api-error.log."
    }

    try {
        Write-Host "Loading the Laya decision model. The first run may download its checkpoint."
        $model = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/warmup" -TimeoutSec 600
        if ($model.status -eq "fallback") {
            Write-Warning $model.reason
        } else {
            Write-Host "Decision model ready: $($model.adapter)"
        }
    } catch {
        if ($env:DS_ADAPTER -eq "laya") { throw "Laya could not start. Check runtime\api-error.log. $($_.Exception.Message)" }
        Write-Warning "Laya could not load; the app will use its offline stand-in. Check runtime\api-error.log."
    }

    Write-Host "Decision Desk API is ready at http://127.0.0.1:8000"
    Write-Host "Starting the dashboard at http://localhost:8501"
    python -m streamlit run ui\Home.py --server.address 127.0.0.1 --server.port 8501
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
finally {
    if ($api -and -not $api.HasExited) { Stop-Process -Id $api.Id -Force -ErrorAction SilentlyContinue }
}
