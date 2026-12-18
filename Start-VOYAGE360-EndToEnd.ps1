<#
.SYNOPSIS
Start the existing VOYAGE360 synthetic laboratory without recreating or reseeding it.
.DESCRIPTION
Requires approved local images, private .env and prepared 20,000-record fixture.
Uses the explicit Docker Desktop context and default Compose project names.
Never builds, pulls, deletes volumes, resets credentials or invokes a fixture writer.
#>
[CmdletBinding()]
param(
    [string]$DockerContext = 'desktop-linux',
    [ValidateRange(1,65535)][int]$Port = 8092,
    [ValidateRange(30,600)][int]$TimeoutSeconds = 180,
    [switch]$NoBrowser,
    [switch]$OpenOptionsLab
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$previousPort = $env:PHASE4_PORT
$previousNetwork = $env:VOYAGE_EXISTING_NETWORK
$base = @('compose','-p','voyage360-dev','-f','compose.yaml','-f','compose.resilience.yaml')
$demo = @('compose','-p','voyage360-phase4','-f','compose.network-demo.yaml')
$worker = @('compose','-p','voyage360-dev','-f','compose.yaml','-f','compose.worker.yaml')
$url = "http://127.0.0.1:$Port"

function Invoke-VoyageDocker {
    param([Parameter(Mandatory)][string[]]$Arguments)
    & docker --context $DockerContext @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Docker operation failed (exit $LASTEXITCODE). Review the command output locally." }
}

function Wait-DbHealth {
    param([string]$Service)
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    do {
        $ids = @(Invoke-VoyageDocker -Arguments ($base + @('ps','-q',$Service)))
        if ($ids.Count -eq 1 -and $ids[0]) {
            $state = Invoke-VoyageDocker -Arguments @('inspect','--format','{{.State.Status}}/{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}',$ids[0])
            if ($state -eq 'running/healthy') { Write-Host "[PASS] $Service healthy"; return }
            if ($state -match '^(exited|dead)/') { throw "$Service stopped unexpectedly. Inspect its logs." }
        }
        Start-Sleep -Seconds 3
    } while ((Get-Date) -lt $deadline)
    throw "$Service did not become healthy. Inspect its logs; do not reseed or delete volumes."
}

Push-Location -LiteralPath $root
try {
    foreach ($path in @('compose.yaml','compose.resilience.yaml','compose.worker.yaml','compose.network-demo.yaml','.env')) {
        if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw "Missing required local file: $path. Restore the approved checkout and private configuration." }
    }
    $engine = Invoke-VoyageDocker -Arguments @('info','--format','{{.OSType}}')
    if ($engine -ne 'linux') { throw 'Expected a Linux Docker engine. Check Docker Desktop and the chosen context.' }
    foreach ($image in @('mongo:7.0','postgres:16-alpine','voyage360-worker:local','ghcr.io/shopify/toxiproxy:2.9.0')) {
        Invoke-VoyageDocker -Arguments @('image','inspect','--format','{{.Id}}',$image) | Out-Null
    }
    $env:PHASE4_PORT = [string]$Port
    $env:VOYAGE_EXISTING_NETWORK = 'voyage360-dev_voyage_network'
    Invoke-VoyageDocker -Arguments ($base + @('config','--quiet'))
    Invoke-VoyageDocker -Arguments ($worker + @('config','--quiet'))

    Write-Host '[1/5] Starting existing databases...'
    Invoke-VoyageDocker -Arguments ($base + @('up','-d','--no-build','--no-recreate','--pull','never','mongo','postgres'))
    Wait-DbHealth -Service 'mongo'
    Wait-DbHealth -Service 'postgres'

    Write-Host '[2/5] Starting shore HTTP service...'
    Invoke-VoyageDocker -Arguments ($base + @('up','-d','--no-build','--no-recreate','--pull','never','shore'))
    Invoke-VoyageDocker -Arguments @('network','inspect','--format','{{.Name}}',$env:VOYAGE_EXISTING_NETWORK) | Out-Null

    Write-Host '[3/5] Checking database connection and synthetic fixture counts (read-only)...'
    Invoke-VoyageDocker -Arguments ($worker + @('run','--rm','--no-deps','--pull','never','worker','python','-m','src.check_connections'))
    $countProbe = "from src.verify_data import read_mongodb,read_postgresql; a,b=len(read_mongodb()),len(read_postgresql()); print('Shore / ship:',a,b); raise SystemExit(0 if (a,b)==(20000,20000) else 2)"
    Invoke-VoyageDocker -Arguments ($worker + @('run','--rm','--no-deps','--pull','never','worker','python','-c',$countProbe))

    Write-Host '[4/5] Starting private runner, dedicated proxy and dashboard...'
    Invoke-VoyageDocker -Arguments ($demo + @('config','--quiet'))
    Invoke-VoyageDocker -Arguments ($demo + @('up','-d','--no-build','--no-recreate','--pull','never','phase4-runner','phase4-toxiproxy','phase4-dashboard'))
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    $ready = $false
    do {
        try {
            $status = Invoke-RestMethod -Uri "$url/api/demo/network" -TimeoutSec 10
            $ready = ($status.available -eq $true)
        } catch { $ready = $false }
        if (-not $ready) { Start-Sleep -Seconds 3 }
    } while (-not $ready -and (Get-Date) -lt $deadline)
    if (-not $ready) { throw 'Network runner did not report availability. Check runner, proxy and dashboard logs.' }
    if ($status.busy -or $status.state -ne 'READY' -or $status.proxy_enabled -ne $true) {
        throw "Runner is available but state is $($status.state), or proxy is disabled. Finish/reset the selected run in the dashboard before starting a new one."
    }
    $sandbox = Invoke-RestMethod -Uri "$url/api/demo/status" -TimeoutSec 10
    if ($sandbox.enabled -ne $true -or $sandbox.active -eq $true) { throw 'Sandbox is disabled or active; finish the current sandbox session first.' }

    Write-Host '[5/5] Verifying the dedicated route and shore HTTP health...'
    $routeDeadline = (Get-Date).AddSeconds($TimeoutSeconds)
    $routeOK = $false
    do {
        try {
            Invoke-VoyageDocker -Arguments ($demo + @('exec','-T','phase4-runner','python','-c',"from src.network_runner import Route; r=Route(); assert r.inspect(); r.check_shore(); print('Shore HTTP: UP')"))
            $routeOK = $true
        } catch { Start-Sleep -Seconds 3 }
    } while (-not $routeOK -and (Get-Date) -lt $routeDeadline)
    if (-not $routeOK) { throw 'Shore health probe through dedicated route failed. Inspect service logs.' }
    Write-Host "[PASS] Laboratory ready: $url/#laboratory" -ForegroundColor Green
    Write-Host 'Counts and route verified; run both acceptance scenarios to prove the six-exception fixture.'
    if (-not $NoBrowser) {
        Start-Process "$url/#laboratory"
        if ($OpenOptionsLab) {
            $optionsFile = Join-Path $root 'web/architecture-options.html'
            if (Test-Path -LiteralPath $optionsFile -PathType Leaf) { Start-Process $optionsFile }
            else { Write-Warning 'Architecture options companion was not found. Live laboratory remains ready.' }
        }
    }
}
catch {
    Write-Warning 'Startup did not finish. Started services are left intact for diagnosis; no volumes were removed.'
    throw
}
finally {
    $env:PHASE4_PORT = $previousPort
    $env:VOYAGE_EXISTING_NETWORK = $previousNetwork
    Pop-Location
}
