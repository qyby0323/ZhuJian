param([Parameter(ValueFromRemainingArguments=$true)][string[]]$PythonArgs)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$runtimeRoot = Join-Path $projectRoot '_internal'
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class ZmgPythonRuntime {
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
    public static extern bool SetDllDirectory(string path);
    [DllImport("python313.dll", CallingConvention=CallingConvention.Cdecl)]
    public static extern int Py_Main(int argc, IntPtr argv);
    [DllImport("python313.dll", CallingConvention=CallingConvention.Cdecl, CharSet=CharSet.Unicode)]
    public static extern void Py_SetPath(string path);
    [DllImport("python313.dll", CallingConvention=CallingConvention.Cdecl, CharSet=CharSet.Unicode)]
    public static extern void Py_SetPythonHome(string path);
}
'@
[ZmgPythonRuntime]::SetDllDirectory($runtimeRoot) | Out-Null
$env:PYTHONHOME = $runtimeRoot
$env:PYTHONPATH = "$runtimeRoot\base_library.zip;$runtimeRoot;$projectRoot"
$env:TCL_LIBRARY = "$runtimeRoot\_tcl_data"
$env:TK_LIBRARY = "$runtimeRoot\_tk_data"
[ZmgPythonRuntime]::Py_SetPythonHome($runtimeRoot)
[ZmgPythonRuntime]::Py_SetPath($env:PYTHONPATH)
$arguments = @('python') + $PythonArgs
$allocated = @()
$pointerArray = [Runtime.InteropServices.Marshal]::AllocHGlobal([IntPtr]::Size * $arguments.Count)
try {
    for ($i=0; $i -lt $arguments.Count; $i++) {
        $pointer = [Runtime.InteropServices.Marshal]::StringToHGlobalUni($arguments[$i])
        $allocated += $pointer
        [Runtime.InteropServices.Marshal]::WriteIntPtr($pointerArray, $i * [IntPtr]::Size, $pointer)
    }
    $result = [ZmgPythonRuntime]::Py_Main($arguments.Count, $pointerArray)
} finally {
    foreach ($pointer in $allocated) { [Runtime.InteropServices.Marshal]::FreeHGlobal($pointer) }
    [Runtime.InteropServices.Marshal]::FreeHGlobal($pointerArray)
}
exit $result
