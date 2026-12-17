using Microsoft.UI.Xaml;

namespace HazeUnlock;

public partial class App : Application
{
    [System.Runtime.InteropServices.DllImport("shell32.dll", CharSet = System.Runtime.InteropServices.CharSet.Unicode, ExactSpelling = true)]
    static extern int SetCurrentProcessExplicitAppUserModelID(string id);

    private Window? window;
    public App() => InitializeComponent();

    protected override void OnLaunched(LaunchActivatedEventArgs args)
    {
        SetCurrentProcessExplicitAppUserModelID("AryanDas.HazeUnlock.Desktop");
        window = new MainWindow();
        window.Activate();
    }
}

