using HazeUnlock;
using Microsoft.Win32;

static void Check(bool value, string name)
{
    if (!value) throw new Exception(name);
    Console.WriteLine("PASS " + name);
}

if (args is ["--frames"])
{
    for (int i = 0; i < 500; ++i) Console.WriteLine("{\"frame\":" + i + "}");
    return;
}

if (args is ["--check-components"])
{
    if (!File.Exists(Project.Python)) throw new Exception("Run from the Haze project.");
    await SetupComponents.PrepareComponents();
    Check(true, "desktop component check with installed environment");
    Console.WriteLine($"Machine cleanup required: {Integration.NeedsMachineCleanup()}");
    return;
}

var temp = Directory.CreateTempSubdirectory("HazeTests-");
var testKey = @"Software\HazeTests-" + Guid.NewGuid().ToString("N");
var marker = Path.Combine(AppContext.BaseDirectory, "project-location.txt");
if (File.Exists(marker)) throw new InvalidOperationException("Run tests from their own output folder.");
File.WriteAllText(marker, temp.FullName);
try
{
    Check(Project.Root == temp.FullName, "isolated project");
    const string mixed = "0Ab!9\"\\foo";
    Check(SetupComponents.PinError(mixed, mixed) == "" && SetupComponents.PinError("0001","0001") == "",
        "mixed PIN and leading zeros");
    Check(SetupComponents.PinError("0Ab!", "0ab!") != "" && SetupComponents.PinError("123", "123") != ""
        && SetupComponents.PinError(new string('1',64), new string('1',64)) != "", "mismatch and limits");
    var source = new DirectoryInfo(AppContext.BaseDirectory).Parent!.Parent!.Parent!.Parent!.FullName;
    foreach (var file in new[] { @"Desktop\setup_backend.py", @"engine\storage.py" })
    {
        Directory.CreateDirectory(Path.GetDirectoryName(Project.FileAt(file))!);
        File.Copy(Path.Combine(source,file), Project.FileAt(file));
    }
    var python = Path.Combine(source, @".venv\Scripts\python.exe");
    foreach (var sample in new[] { mixed, "0012", new string('X', 63) })
    {
        int code = await SetupComponents.RunHidden(python, ["-I", Project.FileAt(@"Desktop\setup_backend.py"), "pin"], sample);
        Check(code == 0 && Project.HasPin, "hidden PIN save and encrypted readback");
    }
    Check(await MainWindow.TestFramePump(), "slow preview drops backlog and keeps final frame");
    using var hive = Registry.CurrentUser.CreateSubKey(testKey);
    Integration.VisitLegacyStartup();
    Check(Integration.ServiceCommand($"\"{Project.Python}\" \"{Project.FileAt(@"service\face_service.py")}\"")
        && !Integration.ServiceCommand("pythonw.exe other.py")
        && !Integration.ServiceCommand(@"python.exe service\presence_service.py"), "scoped legacy discovery");
    var dll = Project.FileAt(Integration.Library);
    Directory.CreateDirectory(Path.GetDirectoryName(dll)!);
    File.WriteAllText(dll, "dummy");
    Integration.SetProvider(hive, dll);
    Check(Integration.Registered(hive), "register");
    using (var provider = hive.OpenSubKey(Integration.Provider, true)) provider!.SetValue("Disabled", 1);
    Check(!Integration.Registered(hive), "disabled provider");
    Integration.SetProvider(hive, dll);
    Check(Integration.Registered(hive), "repair");
    File.Delete(dll);
    Check(!Integration.Registered(hive), "missing DLL");
    Integration.SetProvider(hive, null);
    Integration.SetProvider(hive, null);
    Check(hive.OpenSubKey(Integration.Provider) == null && hive.OpenSubKey(Integration.Clsid) == null,
        "deregister without DLL, repeat");

    // Uninstall removes every staged provider copy and the folder, and nothing else found there.
    var staged = Path.Combine(temp.FullName, "Haze Unlock Sign-in");
    string Copy(char digit, bool extra = false)
    {
        var folder = Path.Combine(staged, new string(digit, 64));
        Directory.CreateDirectory(Path.Combine(folder, "credential_provider"));
        Directory.CreateDirectory(Path.Combine(folder, "assets"));
        File.WriteAllText(Path.Combine(folder, Integration.Library), "dummy");
        File.WriteAllText(Path.Combine(folder, "assets", "hello_verified.wav"), "dummy");
        if (extra) File.WriteAllText(Path.Combine(folder, "notes.txt"), "not Haze's");
        return folder;
    }
    Copy('A'); Copy('B');
    Check(Integration.RemoveStaged(staged, false) && !Directory.Exists(staged), "uninstall removes every staged copy");
    Copy('C');
    var other = Copy('D', extra: true);
    Directory.CreateDirectory(Path.Combine(staged, "Other"));
    Check(Integration.RemoveStaged(staged, false) && !Directory.Exists(Path.Combine(staged, new string('C', 64)))
        && File.Exists(Path.Combine(other, "notes.txt")) && !File.Exists(Path.Combine(other, Integration.Library))
        && Directory.Exists(Path.Combine(staged, "Other")), "uninstall keeps files that are not Haze's");
    var busy = Path.Combine(Copy('E'), Integration.Library);
    using (new FileStream(busy, FileMode.Open, FileAccess.Read, FileShare.Read))
        Check(!Integration.RemoveStaged(staged, false) && File.Exists(busy), "a copy in use is reported");
    Check(Integration.RemoveStaged(staged, false) && !File.Exists(busy), "and removed on retry");

    // Uninstall removes the Python environment and the log, unless a Python still runs from it.
    var venv = Project.FileAt(".venv");
    Directory.CreateDirectory(Path.Combine(venv, "Scripts"));
    File.Copy(python, Path.Combine(venv, @"Scripts\python.exe"));
    File.Copy(Path.Combine(source, @".venv\pyvenv.cfg"), Path.Combine(venv, "pyvenv.cfg"));
    Directory.CreateDirectory(Project.FileAt(".venv-removing-old"));
    var log = Path.Combine(temp.FullName, "HazeUnlock.log");
    File.WriteAllText(log, "log");
    using (var running = System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo(
        Path.Combine(venv, @"Scripts\python.exe"), "-I -c \"import time; time.sleep(20)\"") { CreateNoWindow = true })!)
    {
        await Task.Delay(1500);
        string kept = SetupComponents.RemoveInstalled(log);
        Check(kept.Contains("Python environment") && File.Exists(Path.Combine(venv, @"Scripts\python.exe")) && !File.Exists(log),
            "an environment in use is kept whole");
        running.Kill(true);
        running.WaitForExit();
    }
    Check(SetupComponents.RemoveInstalled(log) == "" && !Directory.Exists(venv)
        && !Directory.EnumerateDirectories(temp.FullName, ".venv*").Any(), "uninstall removes the environment");
    Project.Save(60, "default", "none");
    Project.SaveCamera(3);
    Check(Project.CameraIndex == 3 && Project.Settings()["timeout_seconds"]!.GetValue<int>() == 60, "camera preference");
    foreach (var file in new[] { "face_profile.enc", "credentials.enc", "theme.json", "config.json",
                                 "capture.request", "haze-123.pending", "unrelated.txt" })
        File.WriteAllText(Project.FileAt(@"data\" + file), "dummy");
    static Task Fail() => throw new IOException("Simulated failure");
    static Task Pass() => Task.CompletedTask;
    try { await SetupComponents.ResetEnrollment(Fail, Pass); }
    catch (IOException) { }
    Check(Project.HasFace && Project.HasPin, "failed preparation retains enrollment");
    try { await SetupComponents.ResetEnrollment(Pass, Fail); }
    catch (IOException) { }
    Check(Project.HasFace && Project.HasPin, "cancelled cleanup retains enrollment");
    await SetupComponents.ResetEnrollment(Pass, Pass);
    await SetupComponents.ResetEnrollment(Pass, Pass);
    Check(!Project.HasFace && !Project.HasPin && Project.CameraIndex == 0, "reset twice returns to step one");
    Check(Directory.GetFiles(Project.FileAt("data")).Single() == Project.FileAt(@"data\unrelated.txt"), "scoped reset");
    foreach (var file in new[] { "face_profile.enc", "hazepad_config.json", "brightness_restore.json" })
        File.WriteAllText(Project.FileAt(@"data\" + file), "dummy");
    Project.ClearSetup(everything: true);
    Check(Directory.GetFiles(Project.FileAt("data")).Single() == Project.FileAt(@"data\unrelated.txt"), "uninstall erases settings too");
}
finally
{
    File.Delete(marker);
    Registry.CurrentUser.DeleteSubKeyTree(testKey, false);
    temp.Delete(true);
}

namespace HazeUnlock
{
    public sealed partial class MainWindow
    {
        internal static async Task<bool> TestFramePump()
        {
            using var child = System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo(
                Environment.ProcessPath!, "--frames") { RedirectStandardOutput = true, UseShellExecute = false })!;
            int count = 0, last = -1;
            await foreach (var frame in CameraFrames(child))
            {
                last = frame["frame"]!.GetValue<int>();
                if (++count == 1) await Task.Delay(150);
            }
            return count < 500 && last == 499;
        }
    }
}
