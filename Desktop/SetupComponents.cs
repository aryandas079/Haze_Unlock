using System.Diagnostics;
using static HazeUnlock.Project;

namespace HazeUnlock;

internal static class SetupComponents
{
    // The native provider has a 64-character buffer including the terminator.
    internal const int PinLimit = 63;
    internal static string PinError(string pin, string confirmation)
    {
        if (pin.Length is < 4 or > PinLimit) return "Use 4 to 63 characters.";
        if (pin.Any(c => c < '!' || c > '~')) return "Use English letters, digits or symbols without spaces.";
        return pin == confirmation ? "" : "The PINs don’t match.";
    }

    internal static async Task<int> RunHidden(string exe, string[] args, string? input = null, int seconds = 45, bool reportFailure = false)
    {
        var info = new ProcessStartInfo(exe) { WorkingDirectory = Root, UseShellExecute = false,
            CreateNoWindow = true, RedirectStandardInput = true, RedirectStandardError = true, RedirectStandardOutput = true };
        foreach (var arg in args) info.ArgumentList.Add(arg);
        using var process = await Task.Run(() => Process.Start(info)) ?? throw new IOException("Could not launch setup.");
        var stdout = process.StandardOutput.ReadToEndAsync();
        var stderr = process.StandardError.BaseStream.CopyToAsync(Stream.Null);
        try
        {
            if (input != null)
            {
                var bytes = System.Text.Encoding.ASCII.GetBytes(input);
                try { await process.StandardInput.BaseStream.WriteAsync(bytes); }
                finally { System.Security.Cryptography.CryptographicOperations.ZeroMemory(bytes); }
            }
            process.StandardInput.Close();
            await process.WaitForExitAsync().WaitAsync(TimeSpan.FromSeconds(seconds));
            await Task.WhenAll(stdout, stderr);
            if (process.ExitCode != 0 && reportFailure)
            {
                string reason = (await stdout).Trim();
                throw new IOException(reason.Length > 0 ? reason :
                    $"Component preparation stopped (code {process.ExitCode}). Check Python 3.12 and the Haze installation.");
            }
            return process.ExitCode;
        }
        catch (TimeoutException)
        {
            throw new IOException("Setup timed out waiting for Python. Retry Prepare components.");
        }
        finally { if (!process.HasExited) process.Kill(true); }
    }

    internal static async Task PrepareComponents()
    {
        if (!File.Exists(Python) || !File.Exists(FileAt(@".venv\Scripts\pythonw.exe")))
        {
            var host = new[] { @"Python\pythoncore-3.12-64\python.exe", @"Programs\Python\Python312\python.exe" }
                .Select(p => Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), p))
                .Append(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), @"Python312\python.exe"))
                .FirstOrDefault(File.Exists);
            if (host == null)
            {
                // No Python at all: install it for this user with Windows' own package manager, then carry on.
                try
                {
                    await RunHidden("winget", ["install", "-e", "--id", "Python.Python.3.12", "--scope", "user", "--silent",
                        "--accept-package-agreements", "--accept-source-agreements"], seconds: 900);
                }
                catch (Exception ex) when (ex is not OperationCanceledException) { }
                host = new[] { @"Python\pythoncore-3.12-64\python.exe", @"Programs\Python\Python312\python.exe" }
                    .Select(p => Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), p))
                    .Append(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), @"Python312\python.exe"))
                    .FirstOrDefault(File.Exists);
            }
            if (host == null) throw new IOException("Haze could not install Python 3.12 automatically. Install 64-bit Python 3.12 from python.org and retry Prepare.");
            if (await RunHidden(host, ["-I", "-m", "venv", FileAt(".venv")], seconds: 120) != 0)
                throw new IOException("Could not create the Python environment. Check folder permissions.");
        }
        var script = FileAt(@"Desktop\prepare.py");
        if (!File.Exists(script)) throw new IOException("The Haze setup component is missing. Restore Desktop\\prepare.py.");
        // After an uninstall this downloads every package again, which can take a while on a slow connection.
        await RunHidden(Python, ["-I", "-X", "utf8", script], seconds: 1800, reportFailure: true);
    }

    internal const string LogFile = @"C:\Users\Public\HazeUnlock.log";

    // Uninstall, after the services stopped: the Python environment Prepare components installed and Haze's log.
    // Returns what had to stay, or "" when everything is gone. Python itself is left: other apps may use it.
    internal static string RemoveInstalled(string log = LogFile)
    {
        var kept = new List<string>();
        var venv = FileAt(".venv");
        foreach (var leftover in Directory.EnumerateDirectories(Root, ".venv-removing-*")) TryDelete(leftover);
        if (Directory.Exists(venv))
        {
            if (EnvironmentInUse(venv))
                kept.Add("the Python environment, because a program is still using it (close it and choose Uninstall again)");
            else
            {
                // Move it aside first, so a half-deleted environment never stays where Haze would use it.
                var aside = FileAt(".venv-removing-" + Guid.NewGuid().ToString("N")[..8]);
                try
                {
                    Directory.Move(venv, aside);
                    TryDelete(aside);
                }
                catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
                {
                    kept.Add("the Python environment, because Windows would not let Haze remove it");
                }
            }
        }
        try { File.Delete(log); }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException) { kept.Add("the log in C:\\Users\\Public"); }
        return string.Join("; ", kept);
    }

    static void TryDelete(string folder)
    {
        try { Directory.Delete(folder, true); }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException) { }
    }

    // A Python started from the environment, or one with its packages loaded.
    static bool EnvironmentInUse(string folder)
    {
        var inside = Path.TrimEndingDirectorySeparator(folder) + Path.DirectorySeparatorChar;
        foreach (var process in Process.GetProcesses())
            using (process)
            {
                if (process.Id == Environment.ProcessId || !process.ProcessName.StartsWith("python", StringComparison.OrdinalIgnoreCase)) continue;
                try
                {
                    foreach (ProcessModule module in process.Modules)
                        if (module.FileName.StartsWith(inside, StringComparison.OrdinalIgnoreCase)) return true;
                }
                catch (Exception) { }  // it exited, or belongs to another account
            }
        return false;
    }

    internal static async Task ResetEnrollment(Func<Task> prepare, Func<Task> remove)
    {
        await prepare();
        await remove();
        ClearSetup();
        if (HasFace || HasPin)
            throw new IOException("Haze could not clear the previous enrollment. Check the data folder permissions.");
    }
}
