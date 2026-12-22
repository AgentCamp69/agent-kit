# Installs kit for the current user on Windows 10 and 11. No admin needed.
function Install-Kit {
    $ErrorActionPreference = 'Stop'
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    $src = if ($env:KIT_SRC) { $env:KIT_SRC } else { 'https://raw.githubusercontent.com/AgentCamp69/agent-kit/main/kit.py' }
    $dir = Join-Path $env:LOCALAPPDATA 'Programs\kit'

    function Find-Python {
        $tries = @(@('py', '-3'), @('python'), @('python3'))
        $tries += @(Get-ChildItem "$env:LOCALAPPDATA\Programs\Python\Python3*\python.exe", "$env:ProgramFiles\Python3*\python.exe" -ErrorAction SilentlyContinue |
            ForEach-Object { , @($_.FullName) })
        foreach ($t in $tries) {
            if (-not (Get-Command $t[0] -ErrorAction SilentlyContinue)) { continue }
            # Without Python, Windows has a fake "python" that only opens the Store. It prints nothing useful, so it's skipped.
            $ErrorActionPreference = 'Continue'
            $more = @($t | Select-Object -Skip 1)
            $out = & $t[0] @more -c 'import sys; print(sys.executable if sys.version_info >= (3, 9) else 0)' 2>$null | Select-Object -Last 1
            $ErrorActionPreference = 'Stop'
            if ($out -and (Test-Path $out)) { return $out }
        }
    }

    $py = Find-Python
    if (-not $py) {
        if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
            Write-Host 'kit needs Python. Get it from https://www.python.org/downloads/ and run this again.' -ForegroundColor Yellow
            return
        }
        Write-Host 'Installing Python first...'
        winget install -e --id Python.Python.3.13 --scope user --silent --accept-package-agreements --accept-source-agreements | Out-Host
        $py = Find-Python
        if (-not $py) { Write-Host 'Python did not install. Get it from https://www.python.org/downloads/ and run this again.' -ForegroundColor Yellow; return }
    }

    New-Item -ItemType Directory -Force $dir | Out-Null
    if ($src -like 'http*') { Invoke-WebRequest $src -OutFile "$dir\kit.new.py" -UseBasicParsing } else { Copy-Item $src "$dir\kit.new.py" }
    & $py "$dir\kit.new.py" uuid 1 | Out-Null         # make sure it runs before replacing the old one
    if ($LASTEXITCODE) { throw 'The downloaded file did not run.' }
    Move-Item -Force "$dir\kit.new.py" "$dir\kit.py"
    "@`"$py`" `"%~dp0kit.py`" %*" | Out-File "$dir\kit.cmd" -Encoding oem

    # Add to PATH without expanding %VARIABLES% that are already in it.
    $key = [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey('Environment', $true)
    $path = [string]$key.GetValue('Path', '', 'DoNotExpandEnvironmentNames')
    if (($path -split ';') -notcontains $dir) {
        $key.SetValue('Path', (@($path.TrimEnd(';'), $dir) | Where-Object { $_ }) -join ';', 'ExpandString')
        [Environment]::SetEnvironmentVariable('KIT_INSTALL', $null, 'User')        # tells Windows that PATH changed
    }
    $key.Close()
    if (($env:Path -split ';') -notcontains $dir) { $env:Path += ";$dir" }
    Write-Host 'Installed. Run: kit' -ForegroundColor Green
}
Install-Kit
