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
    $javaMajor = 0
    $releaseFile = Join-Path $homeDir 'release'
    if (Test-Path -LiteralPath $releaseFile) {
        $releaseText = Get-Content -Raw -LiteralPath $releaseFile
        if ($releaseText -match 'JAVA_VERSION="(\d+)') { $javaMajor = [int]$Matches[1] }
    }
    # AOT 编译 + 单线程类加载/GC + 限制启动线程数，降低小型本地看板的启动固定开销。
    $jvmArgs = @('-XX:TieredStopAtLevel=1', '-XX:+UseSerialGC', '-XX:ActiveProcessorCount=2',
                 '-Dspring.aot.enabled=true', '-Dspring.main.lazy-initialization=true')
    $appArgs = @('--logging.level.root=WARN', '--server.tomcat.threads.min-spare=1')
    $archive = Join-Path $PSScriptRoot '.cache/valuation.jsa'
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
        $cdsArgs = @()
        if ($javaMajor -ge 19) {
            $jarTime = (Get-Item -LiteralPath $jar).LastWriteTimeUtc
            $archiveFresh = (Test-Path -LiteralPath $archive) -and ((Get-Item -LiteralPath $archive).LastWriteTimeUtc -ge $jarTime)
            if (!$archiveFresh) {
                Write-Host '正在生成本机启动缓存（首次或重建后需数秒）…'
                New-Item -ItemType Directory -Force -Path (Split-Path -Parent $archive) | Out-Null
                # 旧归档可能是只读的；JVM 不会覆盖已存在的归档，必须先删除，否则会一直沿用旧 jar 的缓存。
                if (Test-Path -LiteralPath $archive) {
                    try {
                        $oldArchive = Get-Item -LiteralPath $archive
                        if ($oldArchive.IsReadOnly) { $oldArchive.IsReadOnly = $false }
                        Remove-Item -LiteralPath $archive -Force
                    } catch {
                        Write-Warning "无法删除旧的启动缓存（$($_.Exception.Message)），将跳过启动缓存直接启动"
                    }
                }
                # 正常退出（exitAfterReady）才能写出 AppCDS 归档；用随机端口避免与已运行实例冲突。
                $trainArgs = $jvmArgs + @("-XX:SharedArchiveFile=$archive", '-XX:+AutoCreateSharedArchive', '-Dvaluation.exitAfterReady=true')
                # Windows PowerShell 5.1 在 Stop 模式下会把原生 stderr（JAVA_TOOL_OPTIONS 提示）当作终止错误，这里只以退出码为准。
                $previousEap = $ErrorActionPreference
                $ErrorActionPreference = 'Continue'
                & "$homeDir\bin\java.exe" @trainArgs -jar $jar '--server.port=0' @appArgs *> (Join-Path $PSScriptRoot '.cache/cds-train.log')
                $trainExit = $LASTEXITCODE
                $ErrorActionPreference = $previousEap
                if ($trainExit -ne 0 -or !(Test-Path -LiteralPath $archive)) {
                    Write-Warning '启动缓存生成失败，将直接启动（不影响功能）；日志见 .cache/cds-train.log'
                }
            }
            if ((Test-Path -LiteralPath $archive) -and ((Get-Item -LiteralPath $archive).LastWriteTimeUtc -ge $jarTime)) {
                $cdsArgs = @("-XX:SharedArchiveFile=$archive")
            }
        }
        Write-Host "http://127.0.0.1:$Port/"
        & "$homeDir\bin\java.exe" @jvmArgs @cdsArgs -jar $jar "--server.port=$Port" "--valuation.instance=$(Get-DashboardIdentity)" @appArgs
        if ($LASTEXITCODE) { throw 'Spring exited with an error' }
    }
} finally { Pop-Location }
