<#
.SYNOPSIS
Gracefully stop only VOYAGE360 laboratory and base services; retain all evidence.
.DESCRIPTION
Refuses to stop an active or unfinished run. If active services cannot be checked,
use -ConfirmIdle only after independently verifying no jobs are running.
Never removes containers, volumes, networks or images.
#>
[CmdletBinding()]
param(
    [string]$DockerContext = 'desktop-linux',
    [ValidateRange(1,65535)][int]$Port = 8092,
    [switch]$ConfirmIdle
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$previousPort = $env:PHASE4_PORT
$previousNetwork = $env:VOYAGE_EXISTING_NETWORK
$base = @('compose','-p','voyage360-dev','-f','compose.yaml','-f','compose.resilience.yaml')
$demo = @('compose','-p','voyage360-phase4','-f','compose.network-demo.yaml')
$url = "http://127.0.0.1:$Port"
function Invoke-VoyageDocker {
    param([Parameter(Mandatory)][string[]]$Arguments)
    & docker --context $DockerContext @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Docker operation failed (exit $LASTEXITCODE). Review output." }
}
Push-Location -LiteralPath $PSScriptRoot
try {
    if (-not (Test-Path -LiteralPath 'compose.network-demo.yaml') -or -not (Test-Path -LiteralPath 'compose.resilience.yaml')) {
        throw 'Run this script from the VOYAGE360 repository root.'
    }
    $engine = Invoke-VoyageDocker -Arguments @('info','--format','{{.OSType}}')
    if ($engine -ne 'linux') { throw 'Expected a Linux Docker engine.' }
    $env:PHASE4_PORT = [string]$Port
    $env:VOYAGE_EXISTING_NETWORK = 'voyage360-dev_voyage_network'
    $demoRunning = @(Invoke-VoyageDocker -Arguments ($demo + @('ps','--status','running','--services')))
    if ($demoRunning.Count -gt 0) {
        $verified = $false
        try {
            $network = Invoke-RestMethod -Uri "$url/api/demo/network" -TimeoutSec 10
            $sandbox = Invoke-RestMethod -Uri "$url/api/demo/status" -TimeoutSec 10
            $verified = ($network.available -eq $true)
        } catch { $verified = $false }
        if ($verified) {
            if ($network.busy -eq $true -or $sandbox.active -eq $true -or
                $network.state -notin @('READY','COMPLETED','FAILED') -or $network.proxy_enabled -ne $true) {
                throw 'An active/unfinished run or disabled link exists. Finish or explicitly reset it in the browser first. Shutdown refused.'
            }
        } elseif (-not $ConfirmIdle) {
            throw 'Unable to verify that the live laboratory is idle. Inspect the UI/container logs; use -ConfirmIdle only after independently confirming no job is active.'
        } else {
            Write-Warning 'Status unavailable. Proceeding based on explicit operator confirmation of idleness.'
        }
    }
    Write-Host '[1/2] Stopping dashboard, dedicated proxy and runner...'
    Invoke-VoyageDocker -Arguments ($demo + @('stop','-t','30','phase4-dashboard','phase4-toxiproxy','phase4-runner'))
    Write-Host '[2/2] Stopping VOYAGE360 base services (including legacy proxy/ship if present)...'
    Invoke-VoyageDocker -Arguments ($base + @('stop','-t','30','shore','ship','toxiproxy','postgres','mongo'))
    Write-Host '[PASS] VOYAGE360 stopped. Containers, volumes, images, networks and evidence retained.' -ForegroundColor Green
    Invoke-VoyageDocker -Arguments ($base + @('ps','-a'))
    Invoke-VoyageDocker -Arguments ($demo + @('ps','-a'))
}
finally {
    $env:PHASE4_PORT = $previousPort
    $env:VOYAGE_EXISTING_NETWORK = $previousNetwork
    Pop-Location
}
