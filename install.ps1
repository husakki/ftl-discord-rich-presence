<#
.SYNOPSIS
    Installer for FTL: Faster Than Light Discord Rich Presence on Windows.
.DESCRIPTION
    Configures icon style (%APPDATA%\ftl-rpc\config.json) and either installs a
    Windows Startup shortcut (default) or prints Steam Launch Options (-NoService).
#>
[CmdletBinding()]
param(
    [switch]$ShipBadge,
    [switch]$ShipBanner,
    [switch]$NoService,
    [switch]$DryRun,
    [switch]$Uninstall,
    [switch]$Help
)

$ErrorActionPreference = "Stop"

if ($Help) {
    @"
Usage: .\install.ps1 [-ShipBadge | -ShipBanner] [-NoService] [-DryRun] [-Uninstall]

Options:
  -ShipBadge    Keep the classic FTL logo as large artwork and show your ship as a small corner icon (default)
  -ShipBanner   Show your ship as the large Discord artwork
  -NoService    Configure style only (no Startup shortcut); prints Steam Launch Options
  -DryRun       Print actions without modifying files or Startup shortcuts
  -Uninstall    Stop running daemon instances and remove the Startup shortcut
"@
    exit 0
}

if ($ShipBadge -and $ShipBanner) {
    [Console]::Error.WriteLine("Cannot combine -ShipBanner and -ShipBadge")
    exit 1
}

$IconStyle = if ($ShipBanner) { "ship-banner" } else { "ship-badge" }
$IconStyleSet = $ShipBadge -or $ShipBanner

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$LauncherPath = Join-Path $ScriptDir "ftl-discord-rpc.pyw"
$AppDataDir = if ($env:APPDATA) { $env:APPDATA } else { Join-Path $HOME "AppData\Roaming" }
$ConfigDir = Join-Path $AppDataDir "ftl-rpc"
$ConfigFile = Join-Path $ConfigDir "config.json"
$StartupDir = Join-Path $AppDataDir "Microsoft\Windows\Start Menu\Programs\Startup"
$ShortcutPath = Join-Path $StartupDir "FTL Discord RPC.lnk"

function Find-PythonW {
    foreach ($candidate in @("pythonw.exe", "pyw.exe", "python.exe")) {
        $cmd = Get-Command $candidate -ErrorAction SilentlyContinue
        if ($cmd) {
            return $cmd.Source
        }
    }
    throw "Python 3 not found in PATH. Install Python 3 from https://www.python.org/downloads/."
}

function Stop-RunningDaemon {
    try {
        $procs = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
            $_.CommandLine -and $_.CommandLine -like "*ftl-discord-rpc.pyw*"
        }
        foreach ($proc in $procs) {
            if ($DryRun) {
                Write-Output "[dry-run] Stop-Process -Id $($proc.ProcessId)"
            } else {
                Stop-Process -Id $proc.ProcessId -Force -ErrorAction SilentlyContinue
            }
        }
    } catch {
        # Best-effort stop; ignore WMI/CIM restrictions.
    }
}

function Set-IconStyleConfig {
    if ($IconStyle -eq "ship-badge" -and -not $IconStyleSet -and -not (Test-Path $ConfigFile)) {
        return
    }
    if ($DryRun) {
        Write-Output "[dry-run] set icon_style=$IconStyle in $ConfigFile"
        return
    }
    New-Item -ItemType Directory -Path $ConfigDir -Force | Out-Null
    $data = @{}
    if (Test-Path $ConfigFile) {
        try {
            $parsed = Get-Content -Raw -Encoding UTF8 $ConfigFile | ConvertFrom-Json
            if ($parsed -is [PSCustomObject]) {
                foreach ($prop in $parsed.PSObject.Properties) {
                    $data[$prop.Name] = $prop.Value
                }
            }
        } catch {
            $data = @{}
        }
    }
    $data["icon_style"] = $IconStyle
    $json = ($data | ConvertTo-Json -Depth 5) + "`n"
    [System.IO.File]::WriteAllText($ConfigFile, $json, [System.Text.UTF8Encoding]::new($false))
}

if ($Uninstall) {
    Write-Output "Uninstalling ftl-discord-rpc..."
    Stop-RunningDaemon
    if (Test-Path $ShortcutPath) {
        if ($DryRun) {
            Write-Output "[dry-run] Remove-Item $ShortcutPath"
        } else {
            Remove-Item -Path $ShortcutPath -Force
        }
    }
    Write-Output "Uninstalled ftl-discord-rpc."
    exit 0
}

$PythonW = Find-PythonW

if ($NoService) {
    Write-Output "Configuring ftl-discord-rpc from $ScriptDir (style: $IconStyle, without background startup)..."
    Set-IconStyleConfig
    Stop-RunningDaemon
    if (Test-Path $ShortcutPath) {
        if ($DryRun) {
            Write-Output "[dry-run] Remove-Item $ShortcutPath"
        } else {
            Remove-Item -Path $ShortcutPath -Force
        }
    }
    Write-Output "Configured ftl-discord-rpc (style: $IconStyle, no background startup)."
    Write-Output "Set FTL's Steam Launch Options to:"
    Write-Output "  `"$PythonW`" `"$LauncherPath`" --wrap -- %command%"
    exit 0
}

Write-Output "Installing ftl-discord-rpc from $ScriptDir (style: $IconStyle)..."
Set-IconStyleConfig
Stop-RunningDaemon

if ($DryRun) {
    Write-Output "[dry-run] Create Startup shortcut $ShortcutPath -> `"$PythonW`" `"$LauncherPath`""
    Write-Output "[dry-run] Start-Process `"$PythonW`" -ArgumentList `"`"$LauncherPath`"`""
} else {
    New-Item -ItemType Directory -Path $StartupDir -Force | Out-Null
    $shell = New-Object -ComObject WScript.Shell
    $shortcut = $shell.CreateShortcut($ShortcutPath)
    $shortcut.TargetPath = $PythonW
    $shortcut.Arguments = "`"$LauncherPath`""
    $shortcut.WorkingDirectory = $ScriptDir
    $shortcut.Description = "FTL: Faster Than Light Discord Rich Presence"
    $shortcut.Save()

    Start-Process -FilePath $PythonW -ArgumentList "`"$LauncherPath`"" -WorkingDirectory $ScriptDir
}

Write-Output "Installed and started FTL Discord RPC (style: $IconStyle)."
Write-Output "Startup shortcut: $ShortcutPath"
