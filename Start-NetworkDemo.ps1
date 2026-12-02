[CmdletBinding()]
param(
    [ValidateRange(1,65535)][int]$Port = 8092,
    [string]$ExistingNetwork = 'voyage360-dev_voyage_network'
)
$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath $PSScriptRoot
$previousPort = $env:PHASE4_PORT
$previousNetwork = $env:VOYAGE_EXISTING_NETWORK
try {
    $env:PHASE4_PORT = [string]$Port
    $env:VOYAGE_EXISTING_NETWORK = $ExistingNetwork
    docker network inspect --format '{{.Name}}' $ExistingNetwork
    if ($LASTEXITCODE) { throw 'Existing voyage network unavailable.' }
    foreach ($image in 'voyage360-worker:local','ghcr.io/shopify/toxiproxy:2.9.0') {
        docker image inspect --format '{{.Id}}' $image
        if ($LASTEXITCODE) { throw "Required local image unavailable: $image" }
    }
    docker compose -f compose.network-demo.yaml config --quiet
    if ($LASTEXITCODE) { throw 'Demo configuration validation failed.' }
    docker compose -f compose.network-demo.yaml up -d --no-build --no-recreate --pull never
    if ($LASTEXITCODE) { throw 'Demo startup failed.' }
    Write-Host "Laboratory: http://127.0.0.1:$Port/#network-resilience"
    Write-Host 'The network controls become available after the dedicated route is verified.'
}
finally {
    $env:PHASE4_PORT = $previousPort
    $env:VOYAGE_EXISTING_NETWORK = $previousNetwork
    Pop-Location
}

