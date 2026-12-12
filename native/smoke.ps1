param([int]$Year=2025)
$ErrorActionPreference="Stop"
$cad="C:\Program Files\Autodesk\AutoCAD $Year"
$root=Join-Path $env:TEMP ("UltraCadCheck-"+[guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory $root | Out-Null
Copy-Item "$cad\Express\brkline.dwg" "$root\test.dwg"
$dll=(Resolve-Path "$PSScriptRoot\UltraCad$Year.dll").Path.Replace('\','/')
@("_.NETLOAD","`"$dll`"","DBSMOKE","_.QUIT","_N","") | Set-Content "$root\test.scr" -Encoding ascii
$p=Start-Process "$cad\accoreconsole.exe" -ArgumentList "/i `"$root\test.dwg`" /s `"$root\test.scr`" /l en-US /isolate DBCheck `"$root`"" -WorkingDirectory $root -WindowStyle Hidden -PassThru -RedirectStandardOutput "$root\log" -RedirectStandardError "$root\err"
if(!$p.WaitForExit(35000)){ $p.Kill(); "Timeout" }
$p.ExitCode
$log=Get-Content "$root\log" -Encoding Unicode -Raw
$root
$log | Select-Object -Last 1
Get-Content "$root\err" -Tail 6
if($log -notmatch 'DBSMOKE_PASS'){throw "Native smoke not verified"}
