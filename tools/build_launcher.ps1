param()
$ErrorActionPreference = 'Stop'

$projectRoot = Split-Path -Parent $PSScriptRoot
$launcherSource = Join-Path $PSScriptRoot 'Launcher.cs'
$launcherOutput = Join-Path $projectRoot '竹间.exe'
$launcherIcon = Join-Path $projectRoot 'assets\brand\zhujian.ico'
$compilerPath = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'

foreach ($requiredPath in @($launcherSource, $launcherIcon, $compilerPath)) {
    if (-not (Test-Path -LiteralPath $requiredPath -PathType Leaf)) {
        throw "Required build file was not found: $requiredPath"
    }
}

# The x64 GUI launcher embeds the generated bamboo-paper icon, loads the adjacent Python DLL,
# and resolves all runtime paths relative to itself.  The old EXE is untouched.
$compilerArguments = @(
    '/nologo',
    '/target:winexe',
    '/platform:x64',
    '/optimize+',
    '/utf8output',
    '/reference:System.Windows.Forms.dll',
    "/win32icon:$launcherIcon",
    "/out:$launcherOutput",
    $launcherSource
)
& $compilerPath @compilerArguments
if ($LASTEXITCODE -ne 0) {
    throw "Launcher compilation failed with exit code $LASTEXITCODE."
}
if (-not (Test-Path -LiteralPath $launcherOutput -PathType Leaf)) {
    throw 'The compiler did not produce the expected launcher.'
}
$launcherFile = Get-Item -LiteralPath $launcherOutput
$launcherHash = Get-FileHash -LiteralPath $launcherOutput -Algorithm SHA256
Write-Output "Built: $($launcherFile.FullName)"
Write-Output "Size: $($launcherFile.Length) bytes"
Write-Output "SHA256: $($launcherHash.Hash)"

# The same launcher activates an isolated example profile when its executable
# name contains 隔离预览. This gives GUI automation and users a safe double-click
# preview without command-line arguments or access to their real collections.
# Old recovery entry names remain compatible; the original 众妙之门.exe is never
# overwritten. All four launchers use the new source layer and generated icon.
foreach ($entryName in @('竹间-隔离预览.exe', '众妙之门-重构版.exe', '清竹笺-隔离预览.exe')) {
    $entryOutput = Join-Path $projectRoot $entryName
    $entryArguments = $compilerArguments | ForEach-Object {
        if ($_ -eq "/out:$launcherOutput") { "/out:$entryOutput" } else { $_ }
    }
    & $compilerPath @entryArguments
    if ($LASTEXITCODE -ne 0) { throw "Compilation of $entryName failed with exit code $LASTEXITCODE." }
    Write-Output "Built compatible entry: $entryOutput"
}
