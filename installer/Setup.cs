using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Windows.Forms;

[assembly: AssemblyTitle("TUF Setup")]
[assembly: AssemblyProduct("TUF")]
[assembly: AssemblyDescription("Installs TUF, your PC assistant")]
[assembly: AssemblyVersion("1.8.2.0")]
[assembly: AssemblyFileVersion("1.8.2.0")]

namespace TufSetup
{
    // TUF-Setup.exe: carries TUF.zip and install.ps1 inside itself, unpacks them to a
    // temporary folder and runs install.ps1 as administrator (see setup.manifest).
    internal static class Program
    {
        [STAThread]
        static int Main()
        {
            Application.EnableVisualStyles();
            string temp = Path.Combine(Path.GetTempPath(), "TUF-Setup-" + Guid.NewGuid().ToString("N"));
            try
            {
                DialogResult go = MessageBox.Show(
                    "Install TUF 1.8.2 (Ollama Cloud API key option, smarter on learning sites)?\n\nIt installs to C:\\Program Files\\TUF and starts with Windows.",
                    "TUF Setup", MessageBoxButtons.YesNo, MessageBoxIcon.Question);
                if (go != DialogResult.Yes) return 2;
                Directory.CreateDirectory(temp);
                Extract("TUF.zip", Path.Combine(temp, "TUF.zip"));
                Extract("install.ps1", Path.Combine(temp, "install.ps1"));
                string powershell = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.System),
                                                 "WindowsPowerShell\\v1.0\\powershell.exe");
                var info = new ProcessStartInfo(powershell,
                    "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File \"" + Path.Combine(temp, "install.ps1") + "\"");
                info.UseShellExecute = false;
                info.CreateNoWindow = true;
                using (Process process = Process.Start(info))
                {
                    process.WaitForExit();
                    return process.ExitCode;
                }
            }
            catch (Exception ex)
            {
                MessageBox.Show("TUF setup failed: " + ex.Message, "TUF Setup", MessageBoxButtons.OK, MessageBoxIcon.Error);
                return 1;
            }
            finally
            {
                try { if (Directory.Exists(temp)) Directory.Delete(temp, true); } catch (Exception) { }
            }
        }

        static void Extract(string name, string path)
        {
            using (Stream source = Assembly.GetExecutingAssembly().GetManifestResourceStream(name))
            {
                if (source == null) throw new FileNotFoundException("The setup file is damaged (" + name + " is missing).");
                using (FileStream target = File.Create(path)) source.CopyTo(target);
            }
        }
    }
}
