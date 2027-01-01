# SPDX-License-Identifier: MIT
# build_mpy.ps1 - precompile the brain's libraries to .mpy (CircuitPython bytecode).
#
# Why: the Pico compiles every imported .py in RAM at boot. noknok.py is ~190 KB
# of source; its parse tree needs large contiguous heap blocks, and on 2 Oct 2026
# it no longer fit (MemoryError at "import noknok", brain never reached WiFi).
# A .mpy is already compiled: it loads with a fraction of the RAM and faster.
# First piece of DEV-38 (one-file UF2 with precompiled/frozen modules).
#
# Rules:
#   - mpy-cross MUST match the CircuitPython version on the Pico (11.0.0 = mpy v6.3, pinned
#     since DEV-357). 10.3.1 is also mpy v6.3 with byte-identical output, so it is the fallback
#     when mpy-cross-11.0.0.exe is not installed yet.
#     Official builds: https://adafruit-circuit-python.s3.amazonaws.com/index.html?prefix=bin/mpy-cross/
#   - code.py and boot.py stay .py (CircuitPython only runs those by name). code.py is a
#     stub; the program is noknok_main.py, built here like a library (DEV-283).
#   - On the Pico a .py beats a .mpy of the same name - delete/rename the .py there.
#   - The repo keeps only the .py sources; .mpy files are build output (pico-deploy).
#
# Usage (PowerShell, from anywhere):
#   .\build_mpy.ps1
#   .\build_mpy.ps1 -MpyCross C:\path\mpy-cross.exe -OutDir C:\somewhere

param(
    [string]$MpyCross = "C:\Users\chris\noknok\tools\mpy-cross\mpy-cross-11.0.0.exe",
    [string]$OutDir   = "C:\Users\chris\noknok\pico-deploy\mpy"
)

$ErrorActionPreference = "Stop"
$src = Join-Path $PSScriptRoot "..\software"

# The libraries code.py and products import. Add new library files here.
$libs = @("noknok.py", "noknok_board.py", "noknok_rpc.py", "noknok_usb.py", "module_flasher.py", "noknok_fetch.py", "noknok_feeds.py", "noknok_clock.py", "noknok_ntp.py", "noknok_guard.py", "noknok_install.py", "noknok_release.py", "noknok_signed.py", "noknok_orders.py", "noknok_update.py", "noknok_sigverify.py",
          # DEV-283: the body of code.py (code.py itself is a stub that imports it)
          "noknok_main.py", "noknok_controls.py", "noknok_pair.py", "noknok_rewifi.py", "noknok_secret.py", "noknok_fit.py", "noknok_signal.py", "noknok_alerts.py",
          # DEV-248: third-party boards library (core + drivers), imported by products that use it
          "noknok_thirdparty.py", "noknok_tp_rpc.py", "noknok_tp_info.py", "noknok_tp_veml7700.py", "noknok_tp_tmp102.py", "noknok_tp_lsm6dsox.py", "noknok_tp_ads1115.py", "noknok_tp_msa311.py", "noknok_tp_ssd1306.py", "noknok_tp_soldered_pir.py")

if (-not (Test-Path $MpyCross) -and -not $PSBoundParameters.ContainsKey("MpyCross")) {
    # Fallback (DEV-357): 10.3.1 emits the same mpy v6.3 bytes as 11.0.0 for these files.
    $old = Join-Path (Split-Path $MpyCross) "mpy-cross-10.3.1.exe"
    if (Test-Path $old) { Write-Warning "mpy-cross-11.0.0.exe not installed, using $old (same mpy v6.3 output)"; $MpyCross = $old }
}
if (-not (Test-Path $MpyCross)) { throw "mpy-cross not found: $MpyCross" }
Write-Output ("Compiler: " + (& $MpyCross --version))
New-Item -ItemType Directory -Force $OutDir | Out-Null

foreach ($lib in $libs) {
    $in  = Join-Path $src $lib
    $out = Join-Path $OutDir ([IO.Path]::ChangeExtension($lib, ".mpy"))
    # -O1 strips assert statements only; docstrings are never kept in .mpy anyway.
    # -s <file name>: no host path inside the .mpy, so this build is byte-identical to
    # tools/image/build_brain_uf2.py's (DEV-38) and tracebacks say "noknok.py".
    & $MpyCross -O1 -s $lib -o $out $in
    if ($LASTEXITCODE -ne 0) { throw "mpy-cross failed on $lib" }
    $kbIn  = [math]::Round((Get-Item $in).Length / 1KB)
    $kbOut = [math]::Round((Get-Item $out).Length / 1KB)
    Write-Output ("{0,-20} {1,4} KB source -> {2,4} KB .mpy" -f $lib, $kbIn, $kbOut)
}
Write-Output "Done: $OutDir"
