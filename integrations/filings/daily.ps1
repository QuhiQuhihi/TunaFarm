param([switch]$Check)

$ErrorActionPreference = 'Stop'
$utf8 = [Text.UTF8Encoding]::new($false)
$OutputEncoding = [Console]::OutputEncoding = $utf8
$base = Join-Path $env:LOCALAPPDATA 'Tuna Farm'
$env:FILINGS_HOME = (Join-Path $base 'Filings').Replace('\', '/')
$reports = Join-Path $env:FILINGS_HOME 'reports'
[void][IO.Directory]::CreateDirectory($reports)
$log = Join-Path $reports ('daily-{0:yyyyMMdd-HHmmss}-{1}.log' -f (Get-Date), $PID)
$python = Join-Path $base 'Research\workspace\feeds\us_peers\.venv\Scripts\python.exe'
$job = Join-Path $PSScriptRoot 'market_job.py'
$compose = Join-Path $PSScriptRoot 'compose.yaml'
$mode = if ($Check) { '--check' } else { '--daily' }

function Write-RefreshLog([string]$Line) {
    $record = '{0:o} {1}' -f [DateTimeOffset]::Now, $Line
    [IO.File]::AppendAllText($log, $record + [Environment]::NewLine, $utf8)
    Write-Host $record
}

function Invoke-RefreshProgram([string]$Program, [string[]]$Arguments) {
    # Windows PowerShell treats native stderr as errors even on successful progress.
    $ErrorActionPreference = 'Continue'
    & $Program @Arguments 2>&1 | ForEach-Object { Write-RefreshLog "$_" }
    if ($LASTEXITCODE -ne 0) {
        throw "$(Split-Path $Program -Leaf) $($Arguments[0]) exited with code $LASTEXITCODE"
    }
}

function Test-DockerReady {
    $ErrorActionPreference = 'Continue'
    $os = & $docker info --format '{{.OSType}}' 2>$null
    return ($LASTEXITCODE -eq 0 -and $os -eq 'linux')
}

try {
    Write-RefreshLog "Starting market_job.py $mode"
    foreach ($path in @($python, $job, $compose, (Join-Path $env:FILINGS_HOME 'ledger.key'))) {
        if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw "Missing file $path" }
    }
    $docker = (Get-Command docker.exe -CommandType Application).Source
    $endpoint = & $docker context inspect --format '{{.Endpoints.docker.Host}}'
    if ($LASTEXITCODE -ne 0 -or $endpoint -notlike 'npipe:////./pipe/*' -or
        ($env:DOCKER_HOST -and $env:DOCKER_HOST -notlike 'npipe:////./pipe/*')) {
        throw 'The filing database requires a local Docker Desktop engine.'
    }
    if (-not (Test-DockerReady)) {
        Write-RefreshLog 'Starting Docker Desktop'
        Invoke-RefreshProgram $docker @('desktop', 'start', '--timeout', '180')
        $deadline = [DateTime]::UtcNow.AddMinutes(2)
        while (-not (Test-DockerReady)) {
            if ([DateTime]::UtcNow -ge $deadline) { throw 'Docker Linux engine unavailable' }
            Start-Sleep -Seconds 5
        }
    }
    Write-RefreshLog 'Waiting for the filing ledger and search service'
    Invoke-RefreshProgram $docker @('compose', '-f', $compose, 'up', '-d', '--wait')
    Invoke-RefreshProgram $python @('-B', '-X', 'utf8', $job, $mode)
    Write-RefreshLog "Completed market_job.py $mode"
} catch {
    Write-RefreshLog "FAILED $($_.Exception.Message)"
    exit 1
}
