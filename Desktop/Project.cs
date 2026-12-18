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
        var packagedBackend = Path.Combine(AppContext.BaseDirectory, "Backend");
        if (Directory.Exists(packagedBackend))
        {
            var local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
#if WINDOWS10_0_19041_0_OR_GREATER
            // Use the physical location of the existing MSIX redirected files.
            // External Python processes do not share the app's LocalAppData redirection.
            if (File.Exists(Path.Combine(AppContext.BaseDirectory, "AppxManifest.xml")))
                local = Path.Combine(Windows.Storage.ApplicationData.Current.LocalCacheFolder.Path, "Local");
#endif
            var root = Path.Combine(local, "Haze Unlock", "Backend");
            foreach (var source in Directory.EnumerateFiles(packagedBackend, "*", SearchOption.AllDirectories))
            {
                var relative = Path.GetRelativePath(packagedBackend, source);
                var target = Path.Combine(root, relative);
                Directory.CreateDirectory(Path.GetDirectoryName(target)!);
                if (!File.Exists(target) || !File.ReadAllBytes(source).AsSpan().SequenceEqual(File.ReadAllBytes(target)))
                    File.Copy(source, target, true);
            }
            return root;
        }
        var location = Path.Combine(AppContext.BaseDirectory, "project-location.txt");
        if (File.Exists(location))
            return Path.GetFullPath(File.ReadAllText(location).Trim());
        for (var dir = new DirectoryInfo(AppContext.BaseDirectory); dir != null; dir = dir.Parent)
            if (File.Exists(Path.Combine(dir.FullName, "setup_face.py"))) return dir.FullName;
        return Environment.CurrentDirectory;
    }

    public static bool Registered() => Integration.Registered(Registry.LocalMachine);
    public static bool HasFace => File.Exists(FileAt(@"data\face_profile.enc"));
    public static bool HasPin => File.Exists(FileAt(@"data\credentials.enc"));
    public static int CameraIndex => Settings()["camera_index"] is JsonValue item
        && item.TryGetValue<int>(out var value) && value is >= 0 and <= 15 ? value : 0;

    // everything also removes the settings an install writes (security options, brightness bookkeeping),
    // which a "Start over" keeps because they are not part of enrollment.
    public static void ClearSetup(bool everything = false)
    {
        var dir = FileAt("data");
        if (!Directory.Exists(dir)) return;
        if ((File.GetAttributes(dir) & FileAttributes.ReparsePoint) != 0)
            throw new IOException("Cannot reset a redirected data folder.");
        foreach (var name in new[] { "credentials.enc", "face_profile.enc", "config.json", "presence_config.json",
                                     "theme.json", "capture.request" })
            File.Delete(Path.Combine(dir, name));
        if (everything)
            foreach (var name in new[] { "hazepad_config.json", "brightness_restore.json" })
                File.Delete(Path.Combine(dir, name));
        foreach (var pending in Directory.EnumerateFiles(dir, "haze-*.pending")) File.Delete(pending);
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
        catch (System.Text.Json.JsonException) { return null; }
    }

    public static async Task<string> Status(int timeout = 1200)
    {
        try
        {
            var data = await SendCommand("STATUS", timeout);
            return data?["status"]?.ToString() switch
            {
                "ready" => "Running",
                "unconfigured" => "Needs enrollment",
                null => "Offline",
                _ => "Unavailable"
            };
        }
        catch (UnauthorizedAccessException) { return "Access denied"; }
    }

    public static JsonObject Settings()
    {
        try { return File.Exists(Config) && JsonNode.Parse(File.ReadAllText(Config)) is JsonObject obj ? obj : new(); }
        catch (System.Text.Json.JsonException) { return new(); }
    }

    public static void SaveCamera(int index)
    {
        var data = Settings();
        data["camera_index"] = index;
        WriteSettings(data);
    }

    // Saves one on/off setting and keeps every other key.
    // Saves how often the walk-away guard checks for you (1..10 seconds), keeping every other key.
    public static void SaveCheckInterval(int seconds)
    {
        var data = Settings();
        data["check_interval_seconds"] = Math.Clamp(seconds, 1, 10);
        WriteSettings(data);
    }

    public static void SaveFlag(string key, bool value)
    {
        var data = Settings();
        data[key] = value;
        WriteSettings(data);
    }

    // Saves one sound setting ("sound" or "failure_sound") and keeps every other key.
    public static void SaveSound(string key, string value)
    {
        var data = Settings();
        data[key] = value;
        WriteSettings(data);
    }

    // Saves only the lock timeout, so choosing it applies at once without touching the sound settings.
    public static void SaveTimeout(int? seconds)
    {
        var data = Settings();
        data["timeout_seconds"] = seconds;
        WriteSettings(data);
    }

    public static void Save(int? seconds, string sound, string failureSound)
    {
        var data = Settings();
        data["timeout_seconds"] = seconds;
        data["sound"] = sound;
        data["failure_sound"] = failureSound;
        WriteSettings(data);
    }

    static void WriteSettings(JsonObject data)
    {
        Directory.CreateDirectory(FileAt("data"));
        var temp = Config + Guid.NewGuid().ToString("N");
        try
        {
            File.WriteAllText(temp, data.ToJsonString());
            File.Move(temp, Config, true);
        }
        finally { File.Delete(temp); }
    }

    public static Process Start(string file, string arguments = "")
    {
        return Process.Start(new ProcessStartInfo(file, arguments)
        {
            WorkingDirectory = Root, UseShellExecute = false, CreateNoWindow = true
        }) ?? throw new InvalidOperationException("Windows could not open the selected tool.");
    }
}
