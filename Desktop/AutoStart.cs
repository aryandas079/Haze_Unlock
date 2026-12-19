using Microsoft.Win32;
using System.Runtime.InteropServices;
using System.Security;
using System.Security.Principal;

namespace HazeUnlock;

// "Start on sign-in": a Task Scheduler sign-in task starts the face service in the background the moment you sign in,
// at normal priority, without opening the app window in the taskbar. It replaces the old Run-key entry, which Windows
// starts behind every other startup app (minutes after sign-in on a busy PC).
internal static class AutoStart
{
    const string RunKey = @"Software\Microsoft\Windows\CurrentVersion\Run";
    const string RunValue = "HazeUnlockService";
    internal const string ServiceTask = "Haze Unlock Face Service";
    internal const string AppTask = "Haze Unlock App";
    internal const string StartupArgument = "--startup";

    static string ServiceExe => Project.FileAt(@".venv\Scripts\pythonw.exe");
    static string ServiceArguments => $"\"{Project.FileAt(@"service\face_service.py")}\"";
    static string AppExe => Environment.ProcessPath!;

    static dynamic Folder()
    {
        dynamic scheduler = Activator.CreateInstance(Type.GetTypeFromProgID("Schedule.Service", true)!)!;
        scheduler.Connect();
        return scheduler.GetFolder(@"\");
    }

    static dynamic? Find(dynamic folder, string name)
    {
        try { return folder.GetTask(name); }
        catch (Exception ex) when (ex.HResult == unchecked((int)0x80070002)) { return null; }
    }

    static bool RunEntry()
    {
        using var key = Registry.CurrentUser.OpenSubKey(RunKey);
        return key?.GetValue(RunValue) != null;
    }

    // On when Haze starts at sign-in, by either path.
    public static bool Enabled()
    {
        try { if (Find(Folder(), ServiceTask) != null) return true; }
        catch (COMException) { }
        catch (UnauthorizedAccessException) { }
        return RunEntry();
    }

    public static void Set(bool enable)
    {
        if (enable && !File.Exists(ServiceExe)) throw new FileNotFoundException("Haze's Python components are not installed. Choose Set up from the beginning in Setup first.");
        try
        {
            var folder = Folder();
            if (enable)
            {
                Register(folder, ServiceTask, "Starts the Haze Unlock face service as soon as you sign in.",
                         ServiceExe, ServiceArguments, Project.Root);
                if (Find(folder, AppTask) != null) folder.DeleteTask(AppTask, 0);
            }
            else
            {
                foreach (var name in new[] { ServiceTask, AppTask })
                    if (Find(folder, name) != null) folder.DeleteTask(name, 0);
            }
            using var key = Registry.CurrentUser.CreateSubKey(RunKey);
            key.DeleteValue(RunValue, false);  // the tasks replace the slow Run entry
        }
        catch (Exception ex) when (enable && ex is COMException or UnauthorizedAccessException)
        {
            // Task Scheduler refused (a policy on this PC): keep the face service starting the slower way.
            using var key = Registry.CurrentUser.CreateSubKey(RunKey);
            key.SetValue(RunValue, $"\"{ServiceExe}\" {ServiceArguments}");
        }
        if (Enabled() != enable) throw new IOException("Windows did not confirm the startup change.");
    }

    // Starts the face service now, unless it is already running, so turning "Open on startup" on does not wait
    // for the next restart. Through its sign-in task when there is one, so the service is not tied to the app.
    public static bool StartServiceNow()
    {
        if (Mutex.TryOpenExisting(@"Global\HazeUnlockDaemon", out var running))
        {
            running.Dispose();
            return false;
        }
        try
        {
            var task = Find(Folder(), ServiceTask);
            if (task != null)
            {
                task.Run(null);
                return true;
            }
        }
        catch (Exception) { }  // no task, or Task Scheduler refused: start it directly
        if (!File.Exists(ServiceExe)) return false;
        Project.Start(ServiceExe, ServiceArguments).Dispose();
        return true;
    }

    // At launch: move an old Run entry over to the fast service task, remove any legacy AppTask, and ensure it runs.
    public static void Refresh()
    {
        try
        {
            var folder = Folder();
            var service = Find(folder, ServiceTask);
            var app = Find(folder, AppTask);
            bool legacy = RunEntry();
            if (service == null && app == null && !legacy) return;  // off
            if (app != null) folder.DeleteTask(AppTask, 0);
            if (legacy || service == null || !Runs(service, ServiceExe, ServiceArguments))
                Set(true);
            StartServiceNow();
        }
        catch (Exception) { }  // a startup preference never stops the app from opening
    }

    static bool Runs(dynamic task, string command, string arguments)
    {
        dynamic action = task.Definition.Actions.Item(1);
        return string.Equals((string)action.Path, command, StringComparison.OrdinalIgnoreCase)
            && (string)action.Arguments == arguments;
    }

    static bool Present(dynamic task)
    {
        dynamic action = task.Definition.Actions.Item(1);
        return File.Exists((string)action.Path) && (string)action.Arguments == StartupArgument;
    }

    static void Register(dynamic folder, string name, string description, string command, string arguments, string workingDirectory)
    {
        var me = WindowsIdentity.GetCurrent();
        static string E(string text) => SecurityElement.Escape(text);
        // Priority 4 runs at normal priority; Task Scheduler's default (7) would start below normal.
        string xml = $"""
            <?xml version="1.0" encoding="UTF-16"?>
            <Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
              <RegistrationInfo><Author>Haze Unlock</Author><Description>{E(description)}</Description></RegistrationInfo>
              <Triggers><LogonTrigger><Enabled>true</Enabled><UserId>{E(me.Name)}</UserId></LogonTrigger></Triggers>
              <Principals><Principal id="Author"><UserId>{E(me.User!.Value)}</UserId><LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel></Principal></Principals>
              <Settings>
                <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
                <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
                <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
                <AllowHardTerminate>true</AllowHardTerminate>
                <StartWhenAvailable>false</StartWhenAvailable>
                <IdleSettings><StopOnIdleEnd>false</StopOnIdleEnd><RestartOnIdle>false</RestartOnIdle></IdleSettings>
                <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
                <Priority>4</Priority>
                <RestartOnFailure><Interval>PT1M</Interval><Count>3</Count></RestartOnFailure>
              </Settings>
              <Actions Context="Author"><Exec><Command>{E(command)}</Command><Arguments>{E(arguments)}</Arguments><WorkingDirectory>{E(workingDirectory)}</WorkingDirectory></Exec></Actions>
            </Task>
            """;
        const int CreateOrUpdate = 6, InteractiveToken = 3;
        folder.RegisterTask(name, xml, CreateOrUpdate, null, null, InteractiveToken);
    }
}
