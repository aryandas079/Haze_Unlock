using System.Diagnostics;
using System.IO.Pipes;
using System.Text.Json.Nodes;
using Microsoft.Win32;

namespace HazeUnlock;

internal static class Project
{
    public static readonly string Root = FindRoot();
    public static string FileAt(string name) => Path.Combine(Root, name);
    public static string Python => FileAt(@".venv\Scripts\python.exe");
    public const string ProviderId = "{C85B5F30-5B1D-4A4A-8A87-3E3F45E412A8}";
    private static string Config => FileAt(@"data\presence_config.json");

    private static string FindRoot()
    {
        if (Directory.Exists(Path.Combine(AppContext.BaseDirectory, "Backend")))
            return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), "Haze Unlock");
        var location = Path.Combine(AppContext.BaseDirectory, "project-location.txt");
        if (File.Exists(location))
            return Path.GetFullPath(File.ReadAllText(location).Trim());
        for (var dir = new DirectoryInfo(AppContext.BaseDirectory); dir != null; dir = dir.Parent)
            if (File.Exists(Path.Combine(dir.FullName, "setup_face.py"))) return dir.FullName;
        return Environment.CurrentDirectory;
    }

    public static bool Registered()
    {
        using var key = Registry.LocalMachine.OpenSubKey(
            @"SOFTWARE\Microsoft\Windows\CurrentVersion\Authentication\Credential Providers\" + ProviderId);
        return key != null;
    }

    public static bool GuardRunning()
    {
        try
        {
            using var guard = Mutex.OpenExisting(@"Global\HazeUnlockPresence");
            return true;
        }
        catch (WaitHandleCannotBeOpenedException) { return false; }
        catch (UnauthorizedAccessException) { return true; }
    }

    // Sends one command to the face service and returns its JSON reply, or null when the service is offline.
    public static async Task<JsonObject?> SendCommand(string command, int timeoutMs = 1500)
    {
        using var pipe = new NamedPipeClientStream(".", "HazeUnlockPipe",
            PipeDirection.InOut, PipeOptions.Asynchronous);
        using var timeout = new CancellationTokenSource(timeoutMs);
        try
        {
            await pipe.ConnectAsync(timeout.Token);
            await pipe.WriteAsync(System.Text.Encoding.UTF8.GetBytes(command + "\n"), timeout.Token);
            using var reader = new StreamReader(pipe);
            var line = await reader.ReadLineAsync(timeout.Token);
            return line == null ? null : JsonNode.Parse(line)?.AsObject();
        }
        catch (OperationCanceledException) { return null; }
        catch (IOException) { return null; }
    }

    public static async Task<string> Status()
    {
        using var pipe = new NamedPipeClientStream(".", "HazeUnlockPipe",
            PipeDirection.InOut, PipeOptions.Asynchronous);
        using var timeout = new CancellationTokenSource(1200);
        try
        {
            await pipe.ConnectAsync(timeout.Token);
            await pipe.WriteAsync("STATUS\n"u8.ToArray(), timeout.Token);
            using var reader = new StreamReader(pipe);
            var line = await reader.ReadLineAsync(timeout.Token);
            return JsonNode.Parse(line ?? "{}")?["status"]?.ToString() switch
            {
                "ready" => "Running",
                "unconfigured" => "Needs enrollment",
                _ => "Unavailable"
            };
        }
        catch (OperationCanceledException) { return "Offline"; }
        catch (IOException) { return "Offline"; }
        catch (UnauthorizedAccessException) { return "Access denied"; }
    }

    public static JsonObject Settings() => File.Exists(Config)
        ? JsonNode.Parse(File.ReadAllText(Config))!.AsObject() : new JsonObject();

    public static void Save(int? seconds, string sound)
    {
        var data = Settings();
        data["timeout_seconds"] = seconds;
        data["sound"] = sound;
        Directory.CreateDirectory(FileAt("data"));
        var temp = Config + Guid.NewGuid().ToString("N");
        try
        {
            File.WriteAllText(temp, data.ToJsonString());
            File.Move(temp, Config, true);
        }
        finally { File.Delete(temp); }
    }

    public static Process Start(string file, string arguments = "", bool admin = false)
    {
        return Process.Start(new ProcessStartInfo(file, arguments)
        {
            WorkingDirectory = Root, UseShellExecute = true, Verb = admin ? "runas" : ""
        }) ?? throw new InvalidOperationException("Windows could not open the selected tool.");
    }
}
