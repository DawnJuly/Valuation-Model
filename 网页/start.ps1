param([switch]$SkipBuild, [switch]$BuildOnly, [switch]$IfNeeded, [int]$Port=8765)
$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    $java = Get-Command javac.exe -ErrorAction SilentlyContinue
    $javaHomes = @($env:JAVA_HOME,$env:Java)
    if ($java) { $javaHomes += (Split-Path (Split-Path $java.Source)) }
    $javaHomes += 'D:\Programming\PyCharm 2024.1.2\jbr'
    $homeDir = $javaHomes | Where-Object { $_ -and (Test-Path "$_\bin\javac.exe") } | Select-Object -First 1
    if (!$homeDir) { throw 'Set JAVA_HOME to a JDK 17 or 21 installation.' }
    $env:JAVA_HOME = $homeDir
    $env:JAVA_TOOL_OPTIONS = "$env:JAVA_TOOL_OPTIONS -Dfile.encoding=UTF-8"
    if ($IfNeeded -and (Test-Path -LiteralPath 'target/valuation.jar')) {
        $lastBuild = (Get-Item -LiteralPath 'target/valuation.jar').LastWriteTimeUtc
        $inputs = @('pom.xml', 'frontend/index.html', 'frontend/mark.svg', 'frontend/package*.json', 'frontend/vite.config.js')
        $files = @(Get-ChildItem -Path $inputs -File)
        $files += Get-ChildItem -Path 'frontend/src', 'src/main' -Recurse
        $SkipBuild = !($files | Where-Object LastWriteTimeUtc -gt $lastBuild | Select-Object -First 1)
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
        & npm.cmd --prefix frontend ci --prefer-offline --no-audit --no-fund
        if ($LASTEXITCODE) { throw 'npm ci failed' }
        & npm.cmd --prefix frontend run build
        if ($LASTEXITCODE) { throw 'Vue build failed' }
        & $maven -B -ntp clean package
        if ($LASTEXITCODE) { throw 'Spring build failed' }
    }
    if (!$BuildOnly) {
        Write-Host "http://127.0.0.1:$Port/"
        & "$homeDir\bin\java.exe" -jar target/valuation.jar "--server.port=$Port"
        if ($LASTEXITCODE) { throw 'Spring exited with an error' }
    }
} finally { Pop-Location }
