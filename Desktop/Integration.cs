using Microsoft.Win32;
using System.Diagnostics;
using System.Security.Cryptography;
using System.Security.Principal;
using static HazeUnlock.Project;

namespace HazeUnlock;

// The elevated instance only manages the fixed Haze provider and legacy startup entries.
// User settings, Python and the camera stay in the unelevated process.
internal static class Integration
{
    internal const string Provider = @"SOFTWARE\Microsoft\Windows\CurrentVersion\Authentication\Credential Providers\" + ProviderId;
    internal const string Clsid = @"SOFTWARE\Classes\CLSID\" + ProviderId;
    internal const string Library = @"credential_provider\FaceCredentialProvider.dll";
    static readonly string[] Assets = ["hello_normal.bmp", "hello_scan.bmp", "hello_wink.bmp",
        "hello_normal.png", "hello_scan.png", "hello_wink.png", "hello_normal_hud.png", "hello_scan_hud.png",
        "hello_wink_hud.png", "hello_verified.wav"];
    static string Destination => Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), "Haze Unlock Sign-in");

    [System.Runtime.InteropServices.DllImport("kernel32.dll", CharSet = System.Runtime.InteropServices.CharSet.Unicode, SetLastError = true)]
    static extern bool MoveFileEx(string existing, string? replacement, int flags);
    const int MOVEFILE_DELAY_UNTIL_REBOOT = 4;

    internal static bool Registered(RegistryKey hive)
    {
        using var provider = hive.OpenSubKey(Provider);
        using var server = hive.OpenSubKey(Clsid + @"\InprocServer32");
        return provider != null && Equals(provider.GetValue("Disabled", 0), 0)
            && server?.GetValue("") is string path && File.Exists(path)
            && Equals(server.GetValue("ThreadingModel"), "Apartment");
    }

    internal static void SetProvider(RegistryKey hive, string? dll)
    {
        if (dll == null)
        {
            hive.DeleteSubKeyTree(Provider, false);
            hive.DeleteSubKeyTree(Clsid, false);
            using var provider = hive.OpenSubKey(Provider);
            using var server = hive.OpenSubKey(Clsid);
            if (provider != null || server != null) throw new IOException();
            return;
        }
        if (!File.Exists(dll)) throw new FileNotFoundException();
        using (var server = hive.CreateSubKey(Clsid + @"\InprocServer32"))
        {
            server.SetValue("", dll);
            server.SetValue("ThreadingModel", "Apartment");
        }
        using (var provider = hive.CreateSubKey(Provider))
        {
            provider.SetValue("", "Haze Unlock");
            provider.SetValue("Disabled", 0);
        }
        using var check = hive.OpenSubKey(Clsid + @"\InprocServer32");
        if (!Registered(hive) || !Equals(check?.GetValue(""), dll)) throw new IOException();
    }

    // Starting Haze at sign-in belongs to this account, so the unelevated app sets it (see AutoStart).
    internal static void Startup(bool enable) => AutoStart.Set(enable);

    static string StageProvider()
    {
        // LogonUI should never load a DLL from the editable project directory.
        var bytes = File.ReadAllBytes(FileAt(Library));
        var version = Convert.ToHexString(SHA256.HashData(bytes));
        var folder = Path.Combine(Destination, version);
        var target = Path.Combine(folder, Library);
        Directory.CreateDirectory(Path.GetDirectoryName(target)!);
        if (!File.Exists(target)) File.WriteAllBytes(target, bytes);
        if (!File.ReadAllBytes(target).SequenceEqual(bytes)) throw new IOException();
        Directory.CreateDirectory(Path.Combine(folder, "assets"));
        foreach (var asset in Assets)
        {
            var source = FileAt(Path.Combine("assets", asset));
            if (File.Exists(source)) File.Copy(source, Path.Combine(folder, "assets", asset), true);
        }
        return target;
    }

    internal static bool ServiceCommand(string command)
    {
        foreach (var script in new[] { @"service\face_service.py", @"service\presence_service.py" })
        {
            if (command.EndsWith(" \"" + FileAt(script) + "\"", StringComparison.OrdinalIgnoreCase)) return true;
            if (command.Contains(FileAt(@".venv\Scripts\"), StringComparison.OrdinalIgnoreCase)
                && command.EndsWith(" " + script, StringComparison.OrdinalIgnoreCase)) return true;
        }
        return false;
    }

    static readonly string[] LegacyTasks = ["HazeUnlockDaemon", "HazeUnlockPresence", "HazeUnlockService"];

    internal static bool NeedsMachineCleanup()
    {
        // Repeating setup after a completed reset should not launch an elevated uninstaller.
        try
        {
            foreach (var view in new[] { RegistryView.Registry64, RegistryView.Registry32 })
            {
                using var machine = RegistryKey.OpenBaseKey(RegistryHive.LocalMachine, view);
                using var provider = machine.OpenSubKey(Provider);
                using var server = machine.OpenSubKey(Clsid);
                if (provider != null || server != null) return true;
            }
            if (Directory.Exists(Destination) && Directory.EnumerateDirectories(Destination).Any(folder =>
                File.Exists(Path.Combine(folder, Library)) ||
                Assets.Any(file => File.Exists(Path.Combine(folder, "assets", file))))) return true;
            if (GuardRunning()) return true;
            if (Mutex.TryOpenExisting(@"Global\HazeUnlockDaemon", out var daemon))
            {
                daemon.Dispose();
                return true;
            }
            dynamic scheduler = Activator.CreateInstance(Type.GetTypeFromProgID("Schedule.Service", true)!)!;
            scheduler.Connect();
            dynamic folder = scheduler.GetFolder(@"\");
            foreach (string name in LegacyTasks)
            {
                try { if (folder.GetTask(name) != null) return true; }
                catch (Exception ex) when (ex.HResult == unchecked((int)0x80070002)) { }
            }
            return false;
        }
        catch { return true; } // Access denied or an incomplete check still requires the helper.
    }

    internal static async Task RemoveForSetup()
    {
        if (await Task.Run(NeedsMachineCleanup) || await Status(250) != "Offline")
            await Apply("uninstall");
        else
            Startup(false);  // the sign-in tasks and any old startup entry
        for (int attempt = 0; attempt < 12; ++attempt)
        {
            if (!GuardRunning() && await Status(300) == "Offline") return;
            await Task.Delay(200);
        }
        throw new IOException("A Haze service is still running. Restart Windows and retry. Your setup data was kept.");
    }

    internal static void VisitLegacyStartup(bool remove = false)
    {
        dynamic scheduler = Activator.CreateInstance(Type.GetTypeFromProgID("Schedule.Service", true)!)!;
        scheduler.Connect();
        dynamic root = scheduler.GetFolder(@"\");
        foreach (dynamic task in root.GetTasks(1))
        {
            string name = task.Name;
            if (LegacyTasks.Contains(name))
            {
                if (!remove) continue;
                if (task.State == 4) task.Stop(0);
                root.DeleteTask(name, 0);
            }
        }

        // Older installers also launched detached copies. Match the exact script, never an image name alone.
        dynamic locator = Activator.CreateInstance(Type.GetTypeFromProgID("WbemScripting.SWbemLocator", true)!)!;
        dynamic wmi = locator.ConnectServer(".", @"root\cimv2");
        foreach (dynamic item in wmi.ExecQuery("SELECT * FROM Win32_Process WHERE Name='pythonw.exe' OR Name='python.exe'"))
        {
            int id;
            try
            {
                object value = item.Properties_.Item("CommandLine").Value;
                if (value is not string command || !ServiceCommand(command)) continue;
                id = Convert.ToInt32(item.Properties_.Item("ProcessId").Value);
            }
            catch (System.Runtime.InteropServices.COMException) { continue; }
            if (!remove) continue;
            try
            {
                using var process = Process.GetProcessById(id);
                if (process.HasExited) continue;
                if (process.ProcessName is not ("python" or "pythonw")) continue;
                process.Kill();
                if (!process.WaitForExit(3000)) throw new IOException();
            }
            catch (ArgumentException) { } // Already stopped by Task Scheduler.
            catch (InvalidOperationException) { }
        }
    }

    internal static int Elevated(string action)
    {
        if (action is not ("register" or "deregister" or "install" or "uninstall")) return 1;
        if (!new WindowsPrincipal(WindowsIdentity.GetCurrent()).IsInRole(WindowsBuiltInRole.Administrator)) return 2;
        var stage = 3;
        try
        {
            using var native = RegistryKey.OpenBaseKey(RegistryHive.LocalMachine, RegistryView.Registry64);
            using var legacy = RegistryKey.OpenBaseKey(RegistryHive.LocalMachine, RegistryView.Registry32);
            bool remove = action is "uninstall" or "deregister";
            var dll = remove ? null : StageProvider();
            stage = 4;
            if (action is "install" or "uninstall") VisitLegacyStartup(remove: true);
            stage = 5;
            legacy.DeleteSubKeyTree(Provider, false);
            legacy.DeleteSubKeyTree(Clsid, false);
            SetProvider(native, dll);
            if (action == "uninstall" && Directory.Exists(Destination))
            {
                stage = 6;
                if (!RemoveStaged(Destination, true)) return 6;
            }
            return 0;
        }
        catch { return stage; }
    }

    // Uninstall: every provider copy Haze staged (each install adds one), then the folder itself. Only Haze's own
    // files and folders are removed, never anything else found there. A copy Windows still has open (LogonUI loads
    // the provider) is deleted when Windows restarts; the registration is already gone, so it is never loaded again.
    internal static bool RemoveStaged(string destination, bool atRestart)
    {
        bool removed = true;
        foreach (var folder in Directory.EnumerateDirectories(destination))
        {
            var name = Path.GetFileName(folder);
            if (name.Length != 64 || !name.All(Uri.IsHexDigit)) continue;
            removed &= Remove(Path.Combine(folder, Library), false, atRestart);
            foreach (var file in Assets)
                removed &= Remove(Path.Combine(folder, "assets", file), false, atRestart);
            // Folders go when empty; one that also holds something else stays, and that is not a failure.
            foreach (var part in new[] { "assets", Path.GetDirectoryName(Library)!, "" })
                Remove(Path.Combine(folder, part), true, atRestart);
        }
        Remove(destination, true, atRestart);  // stays only if something that is not Haze's is in it
        return removed;
    }

    static bool Remove(string path, bool folder, bool atRestart)
    {
        try
        {
            if (!folder) File.Delete(path);
            else if (Directory.Exists(path)) Directory.Delete(path);
            return true;
        }
        catch (DirectoryNotFoundException) { return true; }  // already gone with its folder
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            // A folder is only deleted empty, so it follows the files queued before it.
            return atRestart && MoveFileEx(path, null, MOVEFILE_DELAY_UNTIL_REBOOT);
        }
    }

    internal static async Task Apply(string action)
    {
        var info = new ProcessStartInfo(Environment.ProcessPath!) { UseShellExecute = true, Verb = "runas",
            WorkingDirectory = AppContext.BaseDirectory };
        info.ArgumentList.Add("--integration");
        info.ArgumentList.Add(action);
        using var child = await Task.Run(() => Process.Start(info)) ?? throw new IOException("Could not launch setup.");
        await child.WaitForExitAsync();
        if (child.ExitCode == 6) Startup(false);
        if (child.ExitCode != 0) throw new IOException(child.ExitCode switch {
            2 => "Administrator access is required to change Windows sign-in.",
            3 => "Could not copy the Haze provider. Check the provider DLL and permissions.",
            4 => "Windows could not stop the old Haze tasks or services. Close other Haze instances and retry.",
            5 => "Windows could not update the Haze provider keys. Retry with administrator access.",
            6 => "The provider was removed but Windows still has files open. Restart and retry Uninstall.",
            _ => $"Setup stopped unexpectedly (code {child.ExitCode})."
        });
        bool enable = action is "install" or "register";
        if (Project.Registered() != enable) throw new IOException("Windows did not confirm the registration change.");
        if (action is "install" or "uninstall")
        {
            Startup(enable);
            if (action == "uninstall") await SendCommand("STOP", 350);
        }
    }
}
