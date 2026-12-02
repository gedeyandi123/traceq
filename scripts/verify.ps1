param(
    [ValidateSet("fast", "full")]
    [string]$Mode = "fast",
    [ValidateSet("all", "python", "web")]
    [string]$Scope = "all",
    [string[]]$TestPath = @(),
    [string[]]$DbPath = @(),
    [switch]$Build,
    [switch]$VerboseOutput
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$UvCacheDir = Join-Path $env:TEMP "traceq-uv-cache"
$RuffCacheDir = Join-Path $env:TEMP "traceq-ruff-cache"
$VenvScripts = Join-Path $RepoRoot ".venv\Scripts"

function Format-CompactSummary {
    param([string[]]$Lines)
    $clean = @($Lines | Where-Object { $_ -and $_.Trim() -ne "" })
    if ($clean.Count -eq 0) { return "ok" }
    $summary = @(
        $clean | Where-Object {
            $_ -match '(\d+\s+passed|\d+\s+errors?,|\bPASS\b|Contracts:|\d+/\d+\s+passed|Test Files|Tests\s+\d+|All checks passed|files already formatted|Compiled successfully|Route \(app\))'
        }
    )
    if ($summary.Count -gt 0) {
        return ($summary | Select-Object -Last 3) -join " | "
    }
    return ($clean | Select-Object -Last 1).Trim()
}

function Invoke-Step {
    param(
        [string]$Title,
        [scriptblock]$Action
    )
    if ($VerboseOutput) {
        Write-Host "==> $Title" -ForegroundColor Cyan
        & $Action
        if ($LASTEXITCODE -ne 0) {
            throw "Step failed ($LASTEXITCODE): $Title"
        }
        return
    }
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    $global:LASTEXITCODE = 0
    try {
        $captured = & $Action 2>&1 | ForEach-Object { $_.ToString() }
        $exitCode = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $prevEap
    }
    if ($exitCode -ne 0) {
        Write-Host "FAIL: $Title (exit $exitCode)" -ForegroundColor Red
        if ($captured) { $captured | ForEach-Object { Write-Host $_ } }
        throw "Step failed ($exitCode): $Title"
    }
    $note = Format-CompactSummary $captured
    Write-Host "PASS: $Title -- $note" -ForegroundColor Green
}

function Invoke-PythonTool {
    param(
        [string]$ExeName,
        [string[]]$Arguments
    )
    $LocalExe = Join-Path $VenvScripts "$ExeName.exe"
    if (Test-Path $LocalExe) {
        & $LocalExe @Arguments
    }
    else {
        uv run --no-sync --offline --cache-dir $UvCacheDir $ExeName @Arguments
    }
}

function Split-PathArgs {
    param([string[]]$Paths)
    return @(
        $Paths |
            ForEach-Object { $_ -split "," } |
            ForEach-Object { $_.Trim() } |
            Where-Object { $_ -ne "" }
    )
}

$TestPath = Split-PathArgs $TestPath
$DbPath = Split-PathArgs $DbPath

if ($MyInvocation.InvocationName -ne ".") {
Push-Location $RepoRoot
$PrevVirtualEnv = $env:VIRTUAL_ENV
$PrevPath = $env:PATH
if (Test-Path $VenvScripts) {
    $env:VIRTUAL_ENV = Join-Path $RepoRoot ".venv"
    $env:PATH = "$VenvScripts;$env:PATH"
}
try {
    if ($Scope -in @("all", "python")) {
        if ($Mode -eq "fast") {
            Invoke-Step "Ruff lint & format (local .venv)" {
                Invoke-PythonTool "ruff" @("check", "--cache-dir", $RuffCacheDir, ".")
                if ($LASTEXITCODE -ne 0) { return }
                Invoke-PythonTool "ruff" @("format", "--check", "--cache-dir", $RuffCacheDir, ".")
            }
        }
        else {
            Invoke-Step "All pre-commit hooks" {
                pre-commit run --all-files
            }
        }

        Invoke-Step "Agent hook tests (node)" {
            foreach ($hookTest in @(
                ".claude/hooks/readonly-bash.test.mjs",
                ".claude/hooks/heldout-bash.test.mjs",
                ".agents/hooks/traceq-guard.test.mjs"
            )) {
                node $hookTest
                if ($LASTEXITCODE -ne 0) { return }
            }
        }

        Invoke-Step "Python typecheck (pyright)" {
            $VenvPython = Join-Path $VenvScripts "python.exe"
            if (Test-Path $VenvPython) {
                & $VenvPython -m pyright
            }
            else {
                uv run --no-sync --offline --cache-dir $UvCacheDir pyright
            }
        }

        Invoke-Step "Module boundaries (import-linter)" {
            Invoke-PythonTool "lint-imports" @("--no-cache")
        }

        Invoke-Step "Local socketpair preflight (2s timeout)" {
            $VenvPython = Join-Path $VenvScripts "python.exe"
            $PyExe = if (Test-Path $VenvPython) { $VenvPython } else { "python" }
            $psi = [System.Diagnostics.ProcessStartInfo]::new()
            $psi.FileName = $PyExe
            $psi.Arguments = "-c `"import socket; a, b = socket.socketpair(); a.close(); b.close()`""
            $psi.UseShellExecute = $false
            $psi.RedirectStandardError = $true
            $proc = [System.Diagnostics.Process]::Start($psi)
            if (-not $proc.WaitForExit(2000)) {
                try { $proc.Kill() } catch {}
                throw "Local loopback socketpair() is blocked/hung (Windows sandbox). Re-run scripts/verify.ps1 -Scope python with BypassSandbox: true."
            }
            if ($proc.ExitCode -ne 0) {
                $err = $proc.StandardError.ReadToEnd().Trim()
                throw "Local loopback socketpair() preflight failed ($($proc.ExitCode)): $err. Re-run scripts/verify.ps1 -Scope python with BypassSandbox: true."
            }
            $global:LASTEXITCODE = 0
        }

        if ($Mode -eq "fast") {
            Invoke-Step "Fast Python test suite (not slow and not db)" {
                if ($TestPath.Count -gt 0) {
                    Invoke-PythonTool "pytest" (@("-p", "no:cacheprovider", "-q", "--tb=short") + $TestPath)
                }
                else {
                    Invoke-PythonTool "pytest" @("-p", "no:cacheprovider", "-m", "not slow and not db", "-q", "--tb=short")
                }
            }
            if ($DbPath.Count -gt 0) {
                Invoke-Step "Targeted DB tests" {
                    Invoke-PythonTool "pytest" (@("-p", "no:cacheprovider", "-m", "db", "-q", "--tb=short") + $DbPath)
                }
            }
        }
        else {
            Invoke-Step "Full Python test suite" {
                Invoke-PythonTool "pytest" @("-p", "no:cacheprovider", "-q", "--tb=short")
            }
        }
    }

    if ($Scope -in @("all", "web")) {
        Invoke-Step "Web generated client drift check" {
            Push-Location web
            try {
                $sha = [System.Security.Cryptography.SHA256]::Create()
                $schemaTargets = @("src/api/schema.ts", "src/api/eval-schema.ts")
                $before = @{}
                foreach ($f in $schemaTargets) {
                    $full = Join-Path (Get-Location).Path $f
                    $before[$f] = [System.BitConverter]::ToString($sha.ComputeHash([System.IO.File]::ReadAllBytes($full)))
                }
                npm run generate
                if ($LASTEXITCODE -ne 0) { return }
                $drifted = @()
                foreach ($f in $schemaTargets) {
                    $full = Join-Path (Get-Location).Path $f
                    $after = [System.BitConverter]::ToString($sha.ComputeHash([System.IO.File]::ReadAllBytes($full)))
                    if ($after -ne $before[$f]) {
                        $drifted += $f
                    }
                }
                $sha.Dispose()
                if ($drifted.Count -gt 0) {
                    Write-Output ("Generated TypeScript client drifted: " + ($drifted -join ", ") + ". Re-run `npm --prefix web run generate` and stage updated files.")
                    $global:LASTEXITCODE = 1
                }
            }
            finally {
                Pop-Location
            }
        }

        Invoke-Step "Web typegen, typecheck, lint, & unit tests" {
            Push-Location web
            try {
                npx next typegen
                if ($LASTEXITCODE -ne 0) { return }
                npm run typecheck
                if ($LASTEXITCODE -ne 0) { return }
                npm run lint
                if ($LASTEXITCODE -ne 0) { return }
                npm test
            }
            finally {
                Pop-Location
            }
        }

        if ($Mode -eq "full" -or $Build) {
            Invoke-Step "Web production build" {
                $env:NEXT_TELEMETRY_DISABLED = "1"
                npm --prefix web run build
            }
        }
    }

    Write-Host "Verification ($Mode / $Scope) passed!" -ForegroundColor Green
}
finally {
    $env:VIRTUAL_ENV = $PrevVirtualEnv
    $env:PATH = $PrevPath
    Pop-Location
}
}
