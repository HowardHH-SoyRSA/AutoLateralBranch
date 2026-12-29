// Windows x64 launcher. Builds a private embedded Python directory on first use.
using System;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Net;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Windows.Forms;

[assembly: AssemblyProduct("BranchAngle")]
#if CPU
[assembly: AssemblyTitle("BranchAngle CPU")]
[assembly: AssemblyVersion("1.1.0.0")]
#else
[assembly: AssemblyTitle("BranchAngle GPU")]
[assembly: AssemblyVersion("1.0.0.0")]
#endif

static class Launcher
{
#if CPU
    const string Edition = "CPU";
    const string Size = "Allow 3 GB of free space for setup.";
#else
    const string Edition = "GPU";
    const string Size = "Requires an NVIDIA GPU and a compatible driver. Allow 15 GB of free space for setup.";
#endif
    const string Title = "BranchAngle " + Edition;
    const string PythonUrl = "https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip";
    const string PythonHash = "4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3";
    const string PipUrl = "https://files.pythonhosted.org/packages/44/3c/d717024885424591d5376220b5e836c2d5293ce2011523c9de23ff7bf068/pip-25.3-py3-none-any.whl";
    const string PipHash = "9655943313a94722b7774661c21049070f6bbb0a1516bf02f7c8d5d9201514cd";
    static readonly string Home = AppDomain.CurrentDomain.BaseDirectory;
    static readonly string Runtime = Path.Combine(Home, "runtime");
    static readonly string LogFile = Path.Combine(Home, "setup.log");

    static void Log(string message)
    {
        File.AppendAllText(LogFile, message + Environment.NewLine, Encoding.UTF8);
    }

    static void Get(string url, string path, string expected)
    {
        Log("Downloading " + url);
        using (var client = new WebClient()) client.DownloadFile(url, path);
        using (var file = File.OpenRead(path))
        using (var sha = SHA256.Create())
        {
            string digest = BitConverter.ToString(sha.ComputeHash(file)).Replace("-", "").ToLowerInvariant();
            if (digest != expected) throw new InvalidDataException("Checksum mismatch for " + Path.GetFileName(path));
        }
    }

    // Quote one argument using the Windows C runtime rules.
    static string Quote(string value)
    {
        var result = new StringBuilder("\"");
        int slash = 0;
        foreach (char c in value)
        {
            if (c == '\\') { slash++; continue; }
            if (c == '"') result.Append('\\', 2 * slash + 1);
            else result.Append('\\', slash);
            result.Append(c);
            slash = 0;
        }
        return result.Append('\\', 2 * slash).Append('"').ToString();
    }

    static ProcessStartInfo Python(string exe, string args)
    {
        var opts = new ProcessStartInfo(exe, args);
        opts.WorkingDirectory = Home;
        opts.UseShellExecute = false;
        opts.CreateNoWindow = true;
        foreach (string key in new[] {"PYTHONHOME","PYTHONPATH","QT_PLUGIN_PATH","QT_QPA_PLATFORM_PLUGIN_PATH","QT_QPA_PLATFORM"})
            opts.EnvironmentVariables.Remove(key);
#if CPU
        opts.EnvironmentVariables["CUDA_VISIBLE_DEVICES"] = "-1";
#endif
        return opts;
    }

    static void Setup()
    {
        if (Directory.Exists(Runtime))
            throw new IOException("An incomplete runtime exists. Move it aside and run setup again.");
        string target = Path.Combine(Home, ".setup-" + Guid.NewGuid().ToString("N").Substring(0, 8));
        Directory.CreateDirectory(target);
        Log("Setting up " + Title + " in " + target);
        ServicePointManager.SecurityProtocol = SecurityProtocolType.Tls12;
        string archive = Path.Combine(target, "python.zip");
        Get(PythonUrl, archive, PythonHash);
        ZipFile.ExtractToDirectory(archive, target);
        File.Delete(archive);
        string pip = Path.Combine(target, "pip.zip");
        Get(PipUrl, pip, PipHash);
        string config = Path.Combine(target, "python312._pth");
        File.WriteAllText(config, "python312.zip\n.\npip.zip\n", Encoding.ASCII);
        string site = Path.Combine(target, "Lib", "site-packages");
        var setup = Python(Path.Combine(target, "python.exe"),
            "-B -I -X utf8 -m pip --isolated --disable-pip-version-check --no-input --log " + Quote(LogFile) +
            " install --index-url https://pypi.org/simple --only-binary=:all: --require-hashes --no-compile" +
            " --timeout 120 --retries 5 --target " + Quote(site) + " -r " + Quote(Path.Combine(Home, "requirements.txt")));
        setup.CreateNoWindow = false;
        using (var process = Process.Start(setup))
        {
            process.WaitForExit();
            if (process.ExitCode != 0) throw new IOException("Dependency installation failed. Check setup.log and retry.");
        }
        File.Delete(pip);
        foreach (string dll in new[] {"msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll", "msvcp140_codecvt_ids.dll", "concrt140.dll"})
            File.Copy(Path.Combine(site, "PySide6", dll), Path.Combine(target, dll));
        File.WriteAllText(config, "python312.zip\n.\nLib/site-packages\n../app\nimport site\n", Encoding.ASCII);
        Directory.Move(target, Runtime);
        Log("Completed " + Title);
    }

    [STAThread]
    static int Main(string[] args)
    {
        bool setupOnly = args.Length == 1 && args[0] == "--setup";
        bool test = args.Length == 1 && args[0] == "--self-test";
        try
        {
            string script = Path.Combine(Home, "app", "ui.py");
            string exe = Path.Combine(Runtime, "pythonw.exe");
            if (!File.Exists(script) || !File.Exists(Path.Combine(Home,"models","Arabidopsis.safetensors")) ||
                !File.ReadAllText(Path.Combine(Home, "requirements.txt")).StartsWith("# " + Title + " "))
                throw new IOException("Extract the entire " + Title + " folder and keep its files together.");
            if (!File.Exists(exe))
            {
                if (test) throw new IOException("Complete setup before the self-test.");
                if (!setupOnly && MessageBox.Show(
                    "Install Python and the required packages in this folder? This first step needs internet access. " +
                    Size + "\n\nAfter setup, measurement and training work offline.",
                    Title, MessageBoxButtons.YesNo, MessageBoxIcon.Question) != DialogResult.Yes) return 0;
                Setup();
            }
            if (setupOnly) return 0;
            var command = new StringBuilder("-B -I -X utf8 " + Quote(script));
            foreach (string token in args) command.Append(" ").Append(Quote(token));
            using (var child = Process.Start(Python(exe, command.ToString())))
            {
                child.WaitForExit();
                if (!test && child.ExitCode != 0) MessageBox.Show("Check runs\\desktop.log for startup errors.", Title);
                return child.ExitCode;
            }
        }
        catch (Exception error)
        {
            try { Log(error.ToString()); } catch (IOException) {} catch (UnauthorizedAccessException) {}
            if (!test && !setupOnly) MessageBox.Show(error.Message, Title, MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }
}
