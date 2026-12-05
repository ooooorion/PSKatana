<#
.SYNOPSIS
    Capture a frame from DuckStation so the port can be looked at.

.DESCRIPTION
    DuckStation has no command-line frame dump, and pressing its screenshot key
    would mean synthesising keystrokes into a window, so this copies the window
    itself instead: start the emulator, wait for its window, wait a few seconds,
    then PrintWindow the client area into a PNG. PrintWindow is asked three
    different ways (with the DWM full-content flag, client-only, then a plain
    BitBlt) because a hardware-rendered surface often comes back black on the
    first or second; the least-blank result wins and is reported.

    Runs at the software renderer's 320x240 on purpose: no upscaling filter sits
    between the console's output and the file, which is what "is this accurate"
    needs, and GDI-painted output is what PrintWindow can actually read.

.PARAMETER Game
    .cue or .exe to boot.

.PARAMETER Seconds
    How long to let the game run before the shot: the first frames are the
    boot sequence, and Sonic has to land before the frame is interesting.

.PARAMETER Out
    Where to write the PNG.

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File tools/shot.ps1 `
        -Game .tmp/build/pskatana.cue -Seconds 14 -Out .tmp/shot1.png
#>
param(
    [Parameter(Mandatory = $true)][string]$Game,
    [int]$Seconds = 12,
    [Parameter(Mandatory = $true)][string]$Out,
    [string]$Emulator = "$env:LOCALAPPDATA\Programs\DuckStation\duckstation-qt-x64-ReleaseLTCG.exe",
    [string]$Config = "$env:LOCALAPPDATA\DuckStation\settings.ini",
    [switch]$KeepRunning
)

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing
Add-Type @'
using System;
using System.Runtime.InteropServices;
public class Win {
    [StructLayout(LayoutKind.Sequential)] public struct RECT { public int Left, Top, Right, Bottom; }
    [DllImport("user32.dll")] public static extern bool PrintWindow(IntPtr h, IntPtr hdc, uint flags);
    [DllImport("user32.dll")] public static extern bool GetClientRect(IntPtr h, out RECT r);
    [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
    [DllImport("user32.dll")] public static extern IntPtr GetDC(IntPtr h);
    [DllImport("user32.dll")] public static extern int ReleaseDC(IntPtr h, IntPtr dc);
    [DllImport("user32.dll")] public static extern bool SetWindowPos(IntPtr h, IntPtr after, int x, int y, int cx, int cy, uint flags);
    [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
    [DllImport("gdi32.dll")] public static extern bool BitBlt(IntPtr dst, int x, int y, int w, int hh, IntPtr src, int sx, int sy, uint rop);
}
'@

# Force the software renderer for the duration of the shot: a Vulkan or D3D11
# surface generally comes back black from PrintWindow, and the software path is
# the honest 320x240 picture anyway.
$backup = "$Config.shotbak"
Copy-Item $Config $backup -Force
$ini = Get-Content $Config
$ini = $ini -replace '^Renderer = .*', 'Renderer = Software'
Set-Content -Path $Config -Value $ini -Encoding ascii

$proc = $null
try {
    $proc = Start-Process -FilePath $Emulator -PassThru -ArgumentList @(
        '-batch', '-fastboot', '-nofullscreen', ('"' + (Resolve-Path $Game).Path + '"'))
    Write-Host "started $($proc.Id), waiting for a window"

    $hwnd = [IntPtr]::Zero
    $deadline = (Get-Date).AddSeconds(40)
    while ((Get-Date) -lt $deadline -and $hwnd -eq [IntPtr]::Zero) {
        Start-Sleep -Milliseconds 400
        $proc.Refresh()
        if ($proc.HasExited) { throw "emulator exited before a window appeared" }
        if ($proc.MainWindowHandle -ne [IntPtr]::Zero -and [Win]::IsWindowVisible($proc.MainWindowHandle)) {
            $hwnd = $proc.MainWindowHandle
        }
    }
    if ($hwnd -eq [IntPtr]::Zero) { throw "no window after 40 s" }
    Write-Host "window $hwnd, letting the game run for $Seconds s"
    Start-Sleep -Seconds $Seconds

    $rect = New-Object Win+RECT
    [void][Win]::GetClientRect($hwnd, [ref]$rect)
    $w = $rect.Right - $rect.Left
    $h = $rect.Bottom - $rect.Top
    if ($w -lt 16 -or $h -lt 16) { throw "client area is ${w}x${h}" }
    Write-Host "client ${w}x${h}"

    $best = $null
    $bestScore = -1
    foreach ($flags in @(0x2, 0x0, 0x1)) {
        $bmp = New-Object System.Drawing.Bitmap $w, $h
        $g = [System.Drawing.Graphics]::FromImage($bmp)
        $hdc = $g.GetHdc()
        # 0x2 = PW_RENDERFULLCONTENT, 0x1 = PW_CLIENTONLY, 0 = plain.
        $ok = [Win]::PrintWindow($hwnd, $hdc, [uint32]($flags -bor 0x1))
        $g.ReleaseHdc($hdc)
        $g.Dispose()
        if (-not $ok) { $bmp.Dispose(); continue }

        # Score: how many distinct colours, capped -- a black or blank capture
        # has almost none, a real 320x240 frame has dozens.
        $seen = @{}
        for ($y = 0; $y -lt $h; $y += 4) {
            for ($x = 0; $x -lt $w; $x += 4) {
                $seen[$bmp.GetPixel($x, $y).ToArgb()] = 1
            }
        }
        $score = $seen.Count
        Write-Host ("  PrintWindow flags {0}: {1} distinct colours" -f $flags, $score)
        if ($score -gt $bestScore) {
            if ($best) { $best.Dispose() }
            $best = $bmp
            $bestScore = $score
        } else {
            $bmp.Dispose()
        }
        if ($score -gt 24) { break }
    }

    if (-not $best) { throw "PrintWindow produced nothing" }
    $dir = Split-Path -Parent $Out
    if ($dir -and -not (Test-Path $dir)) { New-Item -ItemType Directory -Path $dir | Out-Null }
    $best.Save((Join-Path (Get-Location) $Out), [System.Drawing.Imaging.ImageFormat]::Png)
    $best.Dispose()
    Write-Host "wrote $Out ($bestScore distinct colours)"
} finally {
    if ($proc -and -not $proc.HasExited -and -not $KeepRunning) {
        try { $proc.CloseMainWindow() | Out-Null } catch {}
        Start-Sleep -Milliseconds 700
        if (-not $proc.HasExited) { Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue }
    }
    if (Test-Path $backup) {
        Copy-Item $backup $Config -Force
        Remove-Item $backup -Force
    }
}
