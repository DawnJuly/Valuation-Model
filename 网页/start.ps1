param([switch]$SkipBuild, [switch]$BuildOnly, [switch]$IfNeeded, [int]$Port=8765)
$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    $jar = Join-Path $PSScriptRoot '构建产物/valuation.jar'
    function Get-DashboardIdentity {
        $file = Get-Item -LiteralPath $jar
        $bytes = [Text.Encoding]::UTF8.GetBytes("$($file.FullName)|$($file.LastWriteTimeUtc.Ticks)|$($file.Length)")
        $hash = [Security.Cryptography.SHA256]::Create()
        try { return [BitConverter]::ToString($hash.ComputeHash($bytes)).Replace('-','') }
        finally { $hash.Dispose() }
    }
    function Test-DashboardRunning {
        $client = [Net.Sockets.TcpClient]::new()
        try {
            if (!$client.ConnectAsync('127.0.0.1',$Port).Wait(100)) { return $false }
            $client.Close()
            $request = [Net.WebRequest]::Create("http://127.0.0.1:$Port/api/instance")
            $request.Proxy = $null
            $request.Timeout = 900
            $request.AllowAutoRedirect = $false
            $response = $request.GetResponse()
            try {
                $reader = [IO.StreamReader]::new($response.GetResponseStream())
                return ($reader.ReadToEnd() -eq (Get-DashboardIdentity))
            } finally { $response.Dispose() }
        } catch { return $false } finally { $client.Dispose() }
    }
    $java = Get-Command javac.exe -ErrorAction SilentlyContinue
    $javaHomes = @($env:JAVA_HOME,$env:Java)
    if ($java) { $javaHomes += (Split-Path (Split-Path $java.Source)) }
    $homeDir = $javaHomes | Where-Object { $_ -and (Test-Path "$_\bin\javac.exe") } | Select-Object -First 1
    if (!$homeDir) { throw 'Set JAVA_HOME to a JDK 17 or 21 installation.' }
    $env:JAVA_HOME = $homeDir
    $env:JAVA_TOOL_OPTIONS = "$env:JAVA_TOOL_OPTIONS -Dfile.encoding=UTF-8"
    if ($IfNeeded -and (Test-Path -LiteralPath '构建产物/valuation.jar')) {
        $lastBuild = (Get-Item -LiteralPath '构建产物/valuation.jar').LastWriteTimeUtc
        $inputs = @('pom.xml', 'start.ps1', '前端/index.html', '前端/mark.svg', '前端/package*.json', '前端/vite.config.js')
        $files = @(Get-ChildItem -Path $inputs -File)
        $files += Get-ChildItem -Path '前端/src', '后端/main', '后端/test' -Recurse
        $SkipBuild = !($files | Where-Object LastWriteTimeUtc -gt $lastBuild | Select-Object -First 1)
    }
    if (!$BuildOnly -and $SkipBuild -and (Test-Path -LiteralPath $jar) -and (Test-DashboardRunning)) {
        Write-Host "http://127.0.0.1:$Port/"
        if ($IfNeeded) { Start-Process "http://127.0.0.1:$Port/" }
        return
    }
    if (!$SkipBuild) {
        $maven = (Get-Command mvn.cmd -ErrorAction SilentlyContinue).Source
        if (!$maven) {
            $maven = '.\.cache\apache-maven-3.9.11\bin\mvn.cmd'
            if (!(Test-Path $maven)) {
                New-Item -ItemType Directory -Force -Path .cache | Out-Null
                Invoke-WebRequest 'https://repo.maven.apache.org/maven2/org/apache/maven/apache-maven/3.9.11/apache-maven-3.9.11-bin.zip' -OutFile .cache/mvn.zip -UseBasicParsing
                if ((Get-FileHash .cache/mvn.zip -Algorithm SHA512).Hash -ne '03E2D65D4483A3396980629F260E25CAC0D8B6F7F2791E4DC20BC83F9514DB8D0F05B0479E699A5F34679250C49C8E52E961262DED468A20DE0BE254D8207076') { throw 'Maven checksum mismatch' }
                Expand-Archive .cache/mvn.zip -DestinationPath .cache -Force
            }
        }
        & npm.cmd --prefix 前端 ci --prefer-offline --no-audit --no-fund
        if ($LASTEXITCODE) { throw 'npm ci failed' }
        & npm.cmd --prefix 前端 run build
        if ($LASTEXITCODE) { throw 'Vue build failed' }
        & $maven -B -ntp clean package
        if ($LASTEXITCODE) { throw 'Spring build failed' }
    }
    if (!$BuildOnly) {
        Write-Host "http://127.0.0.1:$Port/"
        & "$homeDir\bin\java.exe" -XX:TieredStopAtLevel=1 -jar $jar "--server.port=$Port" "--valuation.instance=$(Get-DashboardIdentity)"
        if ($LASTEXITCODE) { throw 'Spring exited with an error' }
    }
} finally { Pop-Location }
