// Windowless entry for the team share: starts tools\team_launcher.ps1 with a
// hidden PowerShell host, so no console window appears. Build with the .NET
// Framework compiler that ships with Windows (see build_launcher_stub.cmd).
using System;
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;

[assembly: System.Reflection.AssemblyTitle("RGBMoCap 团队启动器")]
[assembly: System.Reflection.AssemblyProduct("RGBMoCap")]

static class Program
{
    [STAThread]
    static int Main()
    {
        string root = AppDomain.CurrentDomain.BaseDirectory;
        string script = Path.Combine(root, "tools", "team_launcher.ps1");
        if (!File.Exists(script))
        {
            MessageBox.Show("找不到 tools\team_launcher.ps1。请从共享盘的 RGBMoCap-Desktop 目录启动。",
                "RGBMoCap", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
        string shell = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.System),
            "WindowsPowerShell", "v1.0", "powershell.exe");
        var start = new ProcessStartInfo(shell,
            "-NoLogo -NoProfile -STA -ExecutionPolicy Bypass -WindowStyle Hidden -File \"" + script + "\"")
        {
            UseShellExecute = false,
            CreateNoWindow = true,
            WorkingDirectory = root,
            RedirectStandardError = true,
        };
        try
        {
            using (var process = Process.Start(start))
            {
                string error = process.StandardError.ReadToEnd();
                process.WaitForExit();
                if (process.ExitCode != 0)
                {
                    MessageBox.Show("启动器没有正常打开。\n\n" + (error.Length > 1500 ? error.Substring(error.Length - 1500) : error),
                        "RGBMoCap", MessageBoxButtons.OK, MessageBoxIcon.Error);
                }
                return process.ExitCode;
            }
        }
        catch (Exception error)
        {
            MessageBox.Show("无法启动 PowerShell：" + error.Message, "RGBMoCap", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }
}
