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
        await RunHidden(Python, ["-I", "-X", "utf8", script], seconds: 600, reportFailure: true);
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
