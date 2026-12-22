# Put a "Voice Clone" shortcut (with the app icon) on the Desktop and in the Start menu.
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$shell = New-Object -ComObject WScript.Shell
$places = @(
    [Environment]::GetFolderPath('Desktop'),
    (Join-Path ([Environment]::GetFolderPath('Programs')) '')
)
foreach ($dir in $places) {
    if (-not $dir -or -not (Test-Path $dir)) { continue }
    $lnk = $shell.CreateShortcut((Join-Path $dir 'Voice Clone.lnk'))
    $lnk.TargetPath = Join-Path $root 'run_app.bat'
    $lnk.WorkingDirectory = $root
    $lnk.IconLocation = (Join-Path $root 'assets\icon.ico') + ',0'
    $lnk.Description = 'Voice Clone - local voice cloning'
    $lnk.WindowStyle = 1
    $lnk.Save()
}
Write-Host "Shortcut 'Voice Clone' added to the Desktop and the Start menu."
