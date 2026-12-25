# Umbrix Front installer — Leviathan. Stdlib-only Python, no pip installs.
$ErrorActionPreference = 'Stop'
$src = Split-Path -Parent $MyInvocation.MyCommand.Path
$dst = Join-Path $env:LOCALAPPDATA 'UmbrixFront'
New-Item -ItemType Directory -Force $dst | Out-Null
Copy-Item (Join-Path $src 'umbrix_front.py') $dst -Force
Copy-Item (Join-Path $src 'README.md') $dst -Force -ErrorAction SilentlyContinue
$pyw = (Get-Command pythonw.exe -ErrorAction SilentlyContinue).Source
if (-not $pyw) { $pyw = (Get-Command pyw.exe -ErrorAction SilentlyContinue).Source }
if (-not $pyw) { throw 'Python not found. Install Python 3.11+ from python.org, then rerun.' }
$cmd = "@echo off`r`nstart `"`" `"$pyw`" `"$dst\umbrix_front.py`"`r`n"
Set-Content (Join-Path $dst 'Umbrix.cmd') $cmd -Encoding ASCII
$desktop = [Environment]::GetFolderPath('Desktop')
$shell = New-Object -ComObject WScript.Shell
$lnk = $shell.CreateShortcut((Join-Path $desktop 'Umbrix.lnk'))
$lnk.TargetPath = $pyw
$lnk.Arguments = "`"$dst\umbrix_front.py`""
$lnk.WorkingDirectory = $dst
$lnk.Description = 'Umbrix Front - fast brain, gated hands'
$lnk.Save()
Write-Host "Installed: $dst"
Write-Host "Desktop shortcut: Umbrix.lnk  (double-click to open)"
Write-Host "First run: provider Mock works now. For real vision, get the free Groq key (README) and use API key... in the app."
