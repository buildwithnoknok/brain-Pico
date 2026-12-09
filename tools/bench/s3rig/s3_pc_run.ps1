# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# s3_pc_run.ps1 - DEV-326: hands-free S3 rig run with a Windows PC as the BLE client.
# The bench host (Linux) has the S3's console, the listen-only log adapter and the Shelly plug; this PC has
# the Bluetooth LE adapter. One command runs, without anyone's hands and without a typed code:
#   setup    bench host: factory-reset the brain's setup data, write the bench setup code (NOKNOK_BLE_POP)
#            from the host's own code file, wait until the brain opens its setup routes
#   ble      this PC:    s3_ble_setup.py check / wrongpop / provision (code read from THIS PC's code file)
#            bench host: the join ("Connected") seen on the log adapter
#   cut      bench host: s3_cut.py (real power cut on the plug, log through the cut), then the rejoin
#   restore  bench host: s3_pop.py remove (brain back on the app's default code, for the tablet runs)
# The setup code is never read, printed or put on a command line by this script: s3_ble_setup.py reads it
# from the file here, s3_pop.py from the file on the bench host. Both files hold the same bench code (D-017).
# No debug hook in brain or app (D-006): the brain gets the code the same way a label code is set.
#
# Needs: the bench host's rig reserved under -Who (`rig reserve s3 ...` there), ssh key login to the bench
# host, a venv with bleak + cryptography at %USERPROFILE%\s3rig\venv, the code file (README "Windows BLE host").
# Usage:
#   pwsh s3_pc_run.ps1 -BenchHost agents@<host> -Who <reservation name>
#   pwsh s3_pc_run.ps1 -BenchHost agents@<host> -Who bob-326 -Steps ble -BleModes check   # one part only
# Exit 0 = PASS, 1 = FAIL, 2 = setup problem (rig not reserved, no code file, no adapter, host unreachable).
# Logs: this PC %USERPROFILE%\s3rig\runs\<stamp>\ ; bench host ~/runs/s3/pcrun_<stamp>_*.log

param(
    [string]$BenchHost = $env:S3RIG_BENCH_HOST,
    [Parameter(Mandatory = $true)][string]$Who,
    [string[]]$Steps = @('setup', 'ble', 'cut', 'restore'),
    [string[]]$BleModes = @('check', 'wrongpop', 'provision'),
    [string]$Prefix = '',
    [int]$CutOff = 5,
    [int]$CutCapture = 90,
    [int]$JoinTimeout = 150,
    [string]$PopFile = $(if ($env:S3RIG_POP_FILE) { $env:S3RIG_POP_FILE } else { Join-Path $env:USERPROFILE '.bench-ble-code' }),
    [string]$Python = (Join-Path $env:USERPROFILE 's3rig\venv\Scripts\python.exe')
)

$ErrorActionPreference = 'Stop'
# 'pwsh -File' hands a list over as ONE string ('ble,cut'): split it, and refuse unknown names.
$Steps = @($Steps -split ',' | ForEach-Object { $_.Trim() } | Where-Object { $_ })
$BleModes = @($BleModes -split ',' | ForEach-Object { $_.Trim() } | Where-Object { $_ })
$stamp = Get-Date -Format 'yyyyMMdd_HHmmss'
$runDir = Join-Path $env:USERPROFILE "s3rig\runs\$stamp"
New-Item -ItemType Directory -Force $runDir | Out-Null
$log = Join-Path $runDir 'run.log'
$results = [ordered]@{}

# Remote side (bench host): venv python, tool folder, console port from s3rig.json (nothing secret).
$RV = '~/s3rig/venv/bin/python'
$RT = '~/s3rig/tools/bench/s3rig'
# Sets P in the CALLING shell and stops the remote line when it is empty: an empty PICO_PORT makes pico.py take the
# first Raspberry Pi Pico on the host, i.e. ANOTHER rig's brain (happened 7 Dec 2026). Always follow it with '; '.
$RPORT = 'cd ' + $RT + ' || exit 2; P=$(' + $RV + ' -c "from s3rig_conf import conf;print(conf().get(\"port\",\"\"))"); case "$P" in /*) ;; *) echo "NO_S3_PORT in s3rig.json"; exit 2;; esac; [ -e "$P" ] || { echo "S3_PORT_MISSING $P (keeper not running? systemctl --user status s3-console-keeper)"; exit 2; }'

function Write-Log([string]$text) {
    $line = '{0} {1}' -f (Get-Date -Format 'HH:mm:ss'), $text
    Write-Host $line
    Add-Content -Path $log -Value $line
}

function Invoke-Remote([string]$cmd, [int]$timeoutS = 300) {
    # Runs one shell line on the bench host; returns @{code; out}. 'EXIT=n' is appended by the remote shell.
    $out = & ssh -o BatchMode=yes -o ConnectTimeout=10 -o ServerAliveInterval=15 $BenchHost ($cmd + '; echo EXIT=$?') 2>&1 | Out-String
    $code = 255
    if ($out -match 'EXIT=(\d+)\s*$') { $code = [int]$Matches[1]; $out = $out -replace 'EXIT=\d+\s*$', '' }
    Add-Content -Path $log -Value $out.TrimEnd()
    return @{ code = $code; out = $out.TrimEnd() }
}

function Start-RemoteWait([string]$regex, [int]$timeoutS, [string]$outFile) {
    # Background: wait on the bench host's log adapter for a console line (started BEFORE the action).
    $cmd = "cd $RT && $RV s3_console.py wait '$regex' --timeout $timeoutS --out $outFile; echo EXIT=`$?"
    return Start-Job -ScriptBlock { param($h, $c) & ssh -o BatchMode=yes -o ConnectTimeout=10 $h $c 2>&1 | Out-String } -ArgumentList $BenchHost, $cmd
}

function Get-JobResult($job, [int]$timeoutS) {
    if (-not (Wait-Job $job -Timeout $timeoutS)) { Stop-Job $job; Remove-Job $job -Force; return @{ code = 255; out = 'local timeout' } }
    $out = Receive-Job $job | Out-String
    Remove-Job $job -Force
    $code = 255
    if ($out -match 'EXIT=(\d+)') { $code = [int]$Matches[1] }
    Add-Content -Path $log -Value $out.TrimEnd()
    return @{ code = $code; out = ($out -replace 'EXIT=\d+', '').TrimEnd() }
}

function Set-Result([string]$name, [string]$verdict, [string]$detail) {
    $results[$name] = $verdict
    Write-Log ('STEP {0}: {1} {2}' -f $name, $verdict, $detail)
}

function Exit-Run([int]$code, [string]$why) {
    Write-Log ("RESULT {0} {1} (logs: {2}; bench host ~/runs/s3/pcrun_{3}_*.log)" -f @('PASS', 'FAIL', 'SETUP')[$code], $why, $runDir, $stamp)
    exit $code
}

$badStep = $Steps | Where-Object { $_ -notin @('setup', 'ble', 'cut', 'restore') }
if ($badStep) { Write-Host "RESULT SETUP unknown step(s): $($badStep -join ',')"; exit 2 }

# ---- preflight (nothing touches the brain yet) --------------------------------------------------------
if (-not $BenchHost) { Exit-Run 2 'no -BenchHost (or S3RIG_BENCH_HOST)' }
if (-not (Test-Path $Python)) { Exit-Run 2 "no venv python at $Python (README 'Windows BLE host')" }
& $Python -c 'import bleak, cryptography' 2>$null
if ($LASTEXITCODE -ne 0) { Exit-Run 2 'bleak/cryptography missing in the venv' }
if (-not (Test-Path $PopFile)) { Exit-Run 2 "no setup code file $PopFile (copy it from the bench host, README)" }
# The file's ACL must not let other users read it (Windows has no mode 600). The CONTENT is never read here.
$open = (Get-Acl $PopFile).Access | Where-Object {
    $_.AccessControlType -eq 'Allow' -and $_.IdentityReference -match '(Everyone|Jeder|\\Users$|\\Benutzer$|Authenticated Users|Authentifizierte Benutzer)'
}
if ($open) { Exit-Run 2 "setup code file $PopFile is readable by other users: lock it with icacls (README)" }
$env:S3RIG_POP_FILE = $PopFile

$r = Invoke-Remote '~/bench/rig status'
if ($r.code -ne 0) { Exit-Run 2 "bench host $BenchHost not reachable over ssh" }
$s3line = ($r.out -split "`n" | Where-Object { $_ -match '^s3\s' }) -join ''
if ($s3line -notmatch "RESERVED by $([regex]::Escape($Who))\b") { Exit-Run 2 "rig s3 is not reserved by '$Who' ($($s3line.Trim())) - reserve it first" }
Write-Log "rig s3: $($s3line.Trim())"

if (-not $Prefix) {
    # The brain's setup name = noknok-setup-<last 4 hex of its uid> (as the app-flow runner reads it).
    $r = Invoke-Remote ("$RPORT; PICO_PORT=`$P python3 ~/s3rig/tools/pico.py exec `"import microcontroller as m;print('UID='+m.cpu.uid.hex())`"")
    if ($r.out -match 'UID=([0-9a-f]+)') { $Prefix = 'noknok-setup-' + $Matches[1].Substring($Matches[1].Length - 4) }
    else { Exit-Run 2 'could not read the brain uid over the console' }
}
Write-Log "brain setup name: $Prefix ; steps: $($Steps -join ',') ; ble modes: $($BleModes -join ',')"

# ---- setup: brain into setup mode with the bench code --------------------------------------------------
if ($Steps -contains 'setup') {
    $w = "~/runs/s3/pcrun_${stamp}_setup.log"
    $cmd = "mkdir -p ~/runs/s3; $RPORT; ( $RV s3_console.py wait 'setup routes' --timeout 180 --out $w > /tmp/pcrun_$stamp.wait 2>&1; echo WAIT=`$? >> /tmp/pcrun_$stamp.wait ) & W=`$!; " +
           "F=1; for i in 1 2 3; do sleep 8; PICO_PORT=`$P python3 ~/s3rig/tools/pico.py run ~/bench-install/bench_factory_reset.py 40 | grep -q 'store wifi after: False' && { F=0; break; }; echo RESET_RETRY `$i; done; " +
           "[ `$F = 0 ] && echo FACTORY_RESET_OK && PICO_PORT=`$P $RV s3_pop.py install; wait `$W; cat /tmp/pcrun_$stamp.wait; rm -f /tmp/pcrun_$stamp.wait"
    $r = Invoke-Remote $cmd
    $ok = ($r.out -match 'FACTORY_RESET_OK') -and ($r.out -match 'install: OK') -and ($r.out -match 'RESULT MATCH') -and ($r.out -match 'WAIT=0')
    Set-Result 'setup' $(if ($ok) { 'PASS' } else { 'FAIL' }) '(factory reset + bench code + setup routes up)'
    if (-not $ok) { Exit-Run 1 'brain did not reach setup mode with the bench code' }
}

# ---- ble: the setup session from this PC -------------------------------------------------------------
if ($Steps -contains 'ble') {
    $client = Join-Path $PSScriptRoot 's3_ble_setup.py'
    $joinJob = $null
    if ($BleModes -contains 'provision') { $joinJob = Start-RemoteWait 'Connected' $JoinTimeout "~/runs/s3/pcrun_${stamp}_join.log" }
    $bleOk = $true
    foreach ($m in $BleModes) {
        $json = Join-Path $runDir "ble_$m.json"
        $out = & $Python $client $m --no-install --prefix $Prefix --json $json 2>&1 | Out-String
        $code = $LASTEXITCODE
        Add-Content -Path $log -Value $out.TrimEnd()
        $res = ($out -split "`n" | Where-Object { $_ -match '^RESULT' } | Select-Object -Last 1)
        Set-Result "ble.$m" @('PASS', 'FAIL', 'SETUP')[[Math]::Min($code, 2)] $res
        if ($code -ne 0) { $bleOk = $false; if ($code -eq 2) { break } }
        if ($m -in @('wrongpop', 'lockout', 'tamper', 'replay')) { Start-Sleep -Seconds 8 }   # brain's lockout after a bad session
    }
    if ($joinJob) {
        if ($results['ble.provision'] -eq 'PASS') {
            $j = Get-JobResult $joinJob ($JoinTimeout + 30)
            Set-Result 'ble.join' $(if ($j.code -eq 0) { 'PASS' } else { 'FAIL' }) '(brain console: Connected)'
            if ($j.code -ne 0) { $bleOk = $false }
        } else { Stop-Job $joinJob; Remove-Job $joinJob -Force }
    }
    if (-not $bleOk) { Exit-Run $(if ($results.Values -contains 'SETUP') { 2 } else { 1 }) 'BLE part failed' }
}

# ---- cut: real power cut, log through it, rejoin -----------------------------------------------------
if ($Steps -contains 'cut') {
    $c = "~/runs/s3/pcrun_${stamp}_cut.log"
    $r = Invoke-Remote "cd $RT && $RV s3_cut.py --off $CutOff --capture $CutCapture --expect Connected --out $c"   # PASS = POWERON banner, then the WiFi join
    Set-Result 'cut' $(if ($r.code -eq 0) { 'PASS' } else { 'FAIL' }) "(s3_cut.py exit $($r.code))"
    $j = Invoke-Remote "grep -c 'Connected' $c"
    Set-Result 'cut.rejoin' $(if ($j.code -eq 0) { 'PASS' } else { 'FAIL' }) '(Connected after the cut, from the Store)'
}

# ---- restore: brain back on the app's default code ---------------------------------------------------
if ($Steps -contains 'restore') {
    # The first console open after a cut restarts the S3 (on-board CH340); a try during boot times out: retry.
    $r = Invoke-Remote "$RPORT; for i in 1 2 3; do sleep 10; PICO_PORT=`$P $RV s3_pop.py remove 2>&1 | grep -q 'remove: OK' && { echo 'remove: OK'; break; }; echo REMOVE_RETRY `$i; done"
    Set-Result 'restore' $(if ($r.out -match 'remove: OK') { 'PASS' } else { 'FAIL' }) '(NOKNOK_BLE_POP removed)'
}

if ($results.Count -eq 0) { Exit-Run 2 'no step ran' }
if ($results.Values -contains 'FAIL') { Exit-Run 1 (($results.GetEnumerator() | ForEach-Object { "$($_.Key)=$($_.Value)" }) -join ' ') }
Exit-Run 0 (($results.GetEnumerator() | ForEach-Object { "$($_.Key)=$($_.Value)" }) -join ' ')
