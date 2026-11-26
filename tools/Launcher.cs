using System;
using System.ComponentModel;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Windows.Forms;

[assembly: AssemblyTitle("竹间")]
[assembly: AssemblyDescription("竹间 · 竹间一隅，安放日常")]
[assembly: AssemblyProduct("竹间 Zhujian")]
[assembly: AssemblyVersion("2.1.0.0")]
[assembly: AssemblyFileVersion("2.1.0.0")]

internal static class Launcher
{
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool SetDllDirectory(string path);

    [DllImport("python313.dll", CallingConvention = CallingConvention.Cdecl)]
    private static extern int Py_Main(int argc, IntPtr argv);

    [DllImport("python313.dll", CallingConvention = CallingConvention.Cdecl, CharSet = CharSet.Unicode)]
    private static extern void Py_SetPath(string path);

    [DllImport("python313.dll", CallingConvention = CallingConvention.Cdecl, CharSet = CharSet.Unicode)]
    private static extern void Py_SetPythonHome(string path);

    [STAThread]
    private static int Main(string[] arguments)
    {
        try
        {
            string root = AppDomain.CurrentDomain.BaseDirectory;
            string executable = Assembly.GetEntryAssembly().Location;
            bool isolatedPreview = Path.GetFileNameWithoutExtension(executable).Contains("隔离预览");
            if (isolatedPreview && Array.IndexOf(arguments, "--demo") < 0)
            {
                string[] isolatedArguments = new string[arguments.Length + 1];
                isolatedArguments[0] = "--demo";
                Array.Copy(arguments, 0, isolatedArguments, 1, arguments.Length);
                arguments = isolatedArguments;
            }
            string runtime = Path.Combine(root, "_internal");
            Environment.SetEnvironmentVariable("ZMG_STUDIO_DIAGNOSTIC", null);
            string entry = Path.Combine(root, "run_studio.py");
            RequireFile(entry);
            RequireFile(Path.Combine(runtime, "python313.dll"));
            RequireFile(Path.Combine(runtime, "base_library.zip"));
            if (!SetDllDirectory(runtime))
                throw new Win32Exception(Marshal.GetLastWin32Error());

            string modulePath = Path.Combine(runtime, "base_library.zip") + ";" + runtime + ";" + root;
            Environment.SetEnvironmentVariable("PYTHONHOME", runtime);
            Environment.SetEnvironmentVariable("PYTHONPATH", modulePath);
            Environment.SetEnvironmentVariable("PYTHONNOUSERSITE", "1");
            Environment.SetEnvironmentVariable("PYTHONDONTWRITEBYTECODE", "1");
            Environment.SetEnvironmentVariable("TCL_LIBRARY", Path.Combine(runtime, "_tcl_data"));
            Environment.SetEnvironmentVariable("TK_LIBRARY", Path.Combine(runtime, "_tk_data"));
            // The application resolves its own resources from __file__.  Preserve
            // the caller's working directory for any relative file arguments.
            Py_SetPythonHome(runtime);
            Py_SetPath(modulePath);

            string[] pythonArguments = new string[arguments.Length + 5];
            pythonArguments[0] = executable;
            pythonArguments[1] = "-B";
            pythonArguments[2] = "-X";
            pythonArguments[3] = "utf8";
            pythonArguments[4] = entry;
            Array.Copy(arguments, 0, pythonArguments, 5, arguments.Length);
            int result = RunPython(pythonArguments);
            if (result != 0)
            {
                string diagnosis = Environment.GetEnvironmentVariable("ZMG_STUDIO_DIAGNOSTIC");
                // Automated preview checks report their failure through logs
                // and the exit code; never leave a modal dialog blocking them.
                bool automatedPreview = Array.IndexOf(arguments, "--demo") >= 0 &&
                    Array.IndexOf(arguments, "--demo-autoclose") >= 0;
                if (!automatedPreview)
                    ShowError(String.IsNullOrEmpty(diagnosis)
                        ? "程序未能正常完成启动或运行（退出码 " + result + "）。\n请保留完整程序文件夹后重试。"
                        : diagnosis);
            }
            return result;
        }
        catch (Exception error)
        {
            ShowError("无法启动竹间。\n\n" + error.Message + "\n\n请保持启动器、run_studio.py、studio、assets、recovery 和 _internal 位于同一个程序文件夹。");
            return 1;
        }
    }

    private static int RunPython(string[] arguments)
    {
        IntPtr pointerArray = IntPtr.Zero;
        IntPtr[] pointers = new IntPtr[arguments.Length];
        try
        {
            pointerArray = Marshal.AllocHGlobal(IntPtr.Size * arguments.Length);
            for (int index = 0; index < arguments.Length; index++)
            {
                pointers[index] = Marshal.StringToHGlobalUni(arguments[index]);
                Marshal.WriteIntPtr(pointerArray, index * IntPtr.Size, pointers[index]);
            }
            return Py_Main(arguments.Length, pointerArray);
        }
        finally
        {
            foreach (IntPtr pointer in pointers)
                if (pointer != IntPtr.Zero)
                    Marshal.FreeHGlobal(pointer);
            if (pointerArray != IntPtr.Zero)
                Marshal.FreeHGlobal(pointerArray);
        }
    }

    private static void RequireFile(string path)
    {
        if (!File.Exists(path))
            throw new FileNotFoundException("缺少运行所需文件：" + Path.GetFileName(path), path);
    }

    private static void ShowError(string message)
    {
        MessageBox.Show(message, "竹间 · 启动提示", MessageBoxButtons.OK, MessageBoxIcon.Error);
    }
}
