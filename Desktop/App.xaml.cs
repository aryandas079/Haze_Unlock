using System.Diagnostics;
using System.Text;
using Microsoft.UI.Xaml;

namespace HazeUnlock;

public partial class App : Application
{
    [System.Runtime.InteropServices.DllImport("shell32.dll", CharSet = System.Runtime.InteropServices.CharSet.Unicode, ExactSpelling = true)]
    static extern int SetCurrentProcessExplicitAppUserModelID(string id);

    delegate bool EnumWindowsProc(IntPtr hwnd, IntPtr lParam);
    [System.Runtime.InteropServices.DllImport("user32.dll")] static extern bool EnumWindows(EnumWindowsProc callback, IntPtr lParam);
    [System.Runtime.InteropServices.DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr hwnd, out uint processId);
    [System.Runtime.InteropServices.DllImport("user32.dll", CharSet = System.Runtime.InteropServices.CharSet.Unicode)]
    static extern int GetWindowText(IntPtr hwnd, StringBuilder text, int max);
    [System.Runtime.InteropServices.DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr hwnd);
    [System.Runtime.InteropServices.DllImport("user32.dll")] static extern bool IsIconic(IntPtr hwnd);
    [System.Runtime.InteropServices.DllImport("user32.dll")] static extern bool ShowWindow(IntPtr hwnd, int command);
    [System.Runtime.InteropServices.DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr hwnd);
    const int SW_SHOWMINNOACTIVE = 7, SW_RESTORE = 9;

    private Window? window;
    public App() => InitializeComponent();

    protected override void OnLaunched(LaunchActivatedEventArgs args)
    {
        if (Environment.GetCommandLineArgs() is [_, "--integration", var action])
        {
            Environment.Exit(Integration.Elevated(action));
            return;
        }
        // Opened at sign-in by "Open on startup": start minimized in the taskbar, without taking focus.
        bool atStartup = Environment.GetCommandLineArgs().Contains(AutoStart.StartupArgument);
        var running = OpenWindow();
        if (running != IntPtr.Zero)
        {
            // One Haze window: opening Haze again brings the open one forward.
            if (!atStartup)
            {
                if (IsIconic(running)) ShowWindow(running, SW_RESTORE);
                SetForegroundWindow(running);
            }
            Exit();
            return;
        }
        SetCurrentProcessExplicitAppUserModelID("AryanDas.HazeUnlock.Desktop");
        window = new MainWindow();
        if (atStartup)
            ShowWindow(WinRT.Interop.WindowNative.GetWindowHandle(window), SW_SHOWMINNOACTIVE);
        else
            window.Activate();
        _ = Task.Run(AutoStart.Refresh);
    }

    // The main window of another running Haze Unlock, if any.
    static IntPtr OpenWindow()
    {
        int self = Environment.ProcessId;
        IntPtr found = IntPtr.Zero;
        var title = new StringBuilder(64);
        EnumWindows((hwnd, _) =>
        {
            if (!IsWindowVisible(hwnd)) return true;
            GetWindowThreadProcessId(hwnd, out uint pid);
            if (pid == self) return true;
            title.Clear();
            if (GetWindowText(hwnd, title, title.Capacity) == 0 || title.ToString() != "Haze Unlock") return true;
            try
            {
                using var process = Process.GetProcessById((int)pid);
                if (!string.Equals(process.ProcessName, "HazeUnlock", StringComparison.OrdinalIgnoreCase)) return true;
            }
            catch (ArgumentException) { return true; }
            found = hwnd;
            return false;
        }, IntPtr.Zero);
        return found;
    }
}

