using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using System.ComponentModel;
using static HazeUnlock.SetupComponents;
using static HazeUnlock.Project;

namespace HazeUnlock;

public sealed partial class MainWindow
{
    bool managing;
    bool guided;
    Action? updateGuide;
    Func<Task>? startEnrollment;

    async Task Manage(string label, Func<Task> action)
    {
        if (managing) return;
        if (camera != null) throw new IOException("Stop the camera before changing sign-in.");
        using var gate = new Mutex(false, @"Local\HazeUnlockSetup", out bool available);
        if (!available) throw new IOException("Setup is running in another Haze window.");
        if (Mutex.TryOpenExisting(@"Global\HazeUnlockCamera", out var active))
        {
            active.Dispose();
            throw new IOException("Wait for the other Haze camera session to finish.");
        }
        managing = true;
        foreach (var button in tabButtons) button.IsEnabled = false;
        scroll.IsEnabled = false;
        var progress = new ProgressBar { IsIndeterminate = true, Height = 5, Margin = new Thickness(0,4,0,8) };
        body.Children.Insert(body.Children.IndexOf(notice) + 1, progress);
        void Pending()
        {
            notice.Severity = InfoBarSeverity.Informational;
            notice.Message = label;
            notice.IsOpen = true;
            scroll.ChangeView(0, 0, null, true);
        }
        Pending();
        try { await action(); }
        catch (Win32Exception ex) when (ex.NativeErrorCode == 1223)
        {
            notice.Message = "Windows cancelled the administrator request. You can retry when ready.";
        }
        finally
        {
            progress.IsIndeterminate = false;
            if (body.Children.Contains(progress)) body.Children.Remove(progress);
            managing = false;
            scroll.IsEnabled = true;
            foreach (var button in tabButtons) button.IsEnabled = true;
            if (tab == 1) updateGuide?.Invoke();
        }
    }

    async Task Prepare()
    {
        if (!await Confirm("Prepare components?", "Check components and download missing packages?", "Prepare", "Haze uses Python 3.12 and only downloads missing dependencies from PyPI.")) return;
        await Manage("Checking installed camera and sign-in components…", async () =>
        {
            await PrepareComponents();
            Notify(HasFace ? "Components ready. Your face profile was kept." : "Components ready. Choose Start setup to capture your face.");
        });
    }

    async Task SavePin()
    {
        if (camera != null) throw new IOException("Stop the camera before saving a PIN.");
        if (!File.Exists(Python)) throw new IOException("Prepare components first.");
        var pin = new PasswordBox { Header = "Current Windows PIN", PasswordRevealMode = PasswordRevealMode.Hidden };
        var repeat = new PasswordBox { Header = "Confirm PIN", PasswordRevealMode = PasswordRevealMode.Hidden };
        var error = Label("", 13);
        error.Visibility = Visibility.Collapsed;
        error.Foreground = new Microsoft.UI.Xaml.Media.SolidColorBrush(Microsoft.UI.Colors.Firebrick);
        void ClearError() => error.Visibility = Visibility.Collapsed;
        pin.PasswordChanged += (_, _) => ClearError();
        repeat.PasswordChanged += (_, _) => ClearError();
        var settings = new HyperlinkButton { Content = "Create or change your PIN in Windows", Padding = new Thickness(0,6,0,6),
            NavigateUri = new Uri("ms-settings:signinoptions") };
        var info = Info("Saving your PIN",
            "Use the PIN you unlock Windows with: 4–63 English letters, digits or symbols without spaces. Haze saves an encrypted copy for face sign-in and replaces any earlier one. Only Windows can change or verify your PIN.", settings);
        var panel = Stack(Actions(Label("Enter your device PIN.", 13), info), pin, repeat, error);
        panel.Spacing = 10;
        var dialog = new ContentDialog { XamlRoot = Content.XamlRoot, Title = guided ? "Step 2 of 3 · Save PIN" : "Save PIN for Haze",
            Content = panel, PrimaryButtonText = "Save PIN", CloseButtonText = "Cancel", DefaultButton = ContentDialogButton.Primary };
        dialog.PrimaryButtonClick += (_, args) =>
        {
            error.Text = PinError(pin.Password, repeat.Password);
            args.Cancel = error.Text.Length > 0;
            error.Visibility = args.Cancel ? Visibility.Visible : Visibility.Collapsed;
        };
        try
        {
            if (await dialog.ShowAsync() != ContentDialogResult.Primary) return;
            await Manage("Saving your PIN…", async () =>
            {
                if (await RunHidden(Python, ["-I", FileAt(@"Desktop\setup_backend.py"), "pin"], pin.Password) != 0 || !HasPin)
                    throw new IOException("Could not save your PIN. Check the data folder permissions and Python components.");
                Notify("PIN saved for Haze. Windows will check it at sign-in.");
            });
        }
        finally { pin.Password = repeat.Password = ""; }
        if (HasFace && HasPin && (guided || !Registered())) await Install();
    }

    async Task FaceSaved()
    {
        updateGuide?.Invoke();
        if (guided) { await SavePin(); return; }
        await Manage("Checking the face service…", async () =>
        {
            if (await Status(350) == "Running" || Registered() && HasPin) await RestartService();
            Notify(HasPin ? "Face saved. Choose Install to update Windows integration." : "Face saved. Save your PIN next.");
        });
    }

    async Task Install()
    {
        if (HasFace && !HasPin)
        {
            if (tab != 1) Select(1);
            guided = true;
            await SavePin();
            return;
        }
        if (!HasFace)
        {
            if (tab != 1) Select(1);
            throw new IOException("Start face setup before installing.");
        }
        if (!File.Exists(FileAt(Integration.Library))) throw new IOException("The Haze provider DLL is missing. Restore it before installing.");
        if (!await Confirm(guided ? "Step 3 of 3 · Install" : "Install Windows integration?",
            "Enable Haze sign-in and startup? Photos or videos may fool an RGB camera.", "Install", "This replaces earlier Haze startup tasks. After restarting, sign in through Windows once to start Haze. Keep another sign-in method available.")) return;
        await Manage("Checking enrollment and installing Windows integration…", async () =>
        {
            if (!File.Exists(Python)) throw new IOException("Prepare components first.");
            int result = await RunHidden(Python, ["-I", FileAt(@"Desktop\setup_backend.py"), "check"]);
            if (result != 0) throw new IOException(result switch {
                2 => "Could not read the saved face. Capture your face again.",
                3 => "Could not read the saved PIN. Save it again for this account.",
                _ => "Camera components could not load. Choose Prepare components and retry."
            });
            await Integration.Apply("install");
            notice.Message = "Starting the face service…";
            await RestartService();
            guided = false;
            Notify("Installed. The provider is registered and the face service is running. You can test your face in Camera.");
        });
    }

    async Task Remove(bool reset)
    {
        if (!await Confirm(reset ? "Set up from the beginning?" : "Uninstall Haze Unlock?",
            reset ? "Permanently erase Haze face data, saved credentials and settings, and remove Windows integration?"
                  : "Remove Haze sign-in, startup, every Windows registry entry and file Haze added, and the Python components it installed, and erase your face data, saved PIN and settings?",
            reset ? "Erase and start over" : "Uninstall everything",
            reset ? "Haze first installs any missing components, then removes the old setup and takes you through face setup. Your Windows PIN and photos stay unchanged. You choose when to start the camera."
                  : "Your Windows PIN and photos stay unchanged. This cannot be undone. To use Haze again, choose Set up from the beginning: it installs everything again first.")) return;
        StopCamera();
        for (int i = 0; i < 30; i++)
        {
            if (!Mutex.TryOpenExisting(@"Global\HazeUnlockCamera", out var active)) break;
            active.Dispose();
            await Task.Delay(50);
        }
        bool complete = false;
        await Manage(reset ? "Checking components before erasing anything…" : "Removing Haze sign-in and startup…", async () =>
        {
            if (reset)
            {
                await ResetEnrollment(async () =>
                {
                    if (!File.Exists(Python))
                        notice.Message = "Installing Python and Haze’s components. The first time takes a few minutes…";
                    await PrepareComponents();
                }, async () =>
                {
                    notice.Message = "Removing the previous Haze setup…";
                    await Integration.RemoveForSetup();
                });
                complete = true;
            }
            else
            {
                await Integration.RemoveForSetup();
                ClearSetup(everything: true);
                if (HasFace || HasPin)
                    throw new IOException("Windows integration was removed, but Haze could not erase its data. Check the data folder permissions.");
                notice.Message = "Removing the Python components Haze installed…";
                string kept = await Task.Run(() => RemoveInstalled());
                guided = false;
                Notify(kept.Length == 0
                    ? "Haze was uninstalled: Windows integration, startup, its Python components, saved face, PIN and settings are gone."
                    : "Haze was uninstalled, but it had to keep " + kept + ".", kept.Length > 0);
            }
        });
        // Only rebuild the page after the operation has released its lock and re-enabled the UI.
        if (!complete) return;
        Palette.Load();
        guided = true;
        tab = -1;
        Select(1);
        Notify("Setup reset. Camera components are ready. Choose Start setup when you’re ready.");
        var dialog = new ContentDialog
        {
            XamlRoot = Content.XamlRoot,
            Title = "Step 1 of 3 · Capture your face",
            Content = Stack(
                new ProgressBar { Maximum = 3, Value = 1, Margin = new Thickness(0,0,0,12) },
                WithInfo("Follow the seven camera prompts.", "Sit facing the camera in even light. Next, save your PIN and install Windows sign-in.")),
            PrimaryButtonText = "Start camera", CloseButtonText = "Later",
            DefaultButton = ContentDialogButton.Primary
        };
        if (await dialog.ShowAsync() == ContentDialogResult.Primary && startEnrollment != null)
        {
            notice.IsOpen = false;
            await startEnrollment();
        }
    }

    Task ResetSetup() => Remove(true);
    Button Installer(bool remove) => ButtonFor(remove ? "Uninstall" : "Install", remove ? () => Remove(false) : Install);

    Button Registration(bool remove) => ButtonFor(remove ? "Deregister" : "Register", async () =>
    {
        if (!await Confirm(remove ? "Deregister Haze Unlock?" : "Register Haze Unlock?",
            "Windows will ask for administrator access.",
            remove ? "Deregister" : "Register", "Only the Haze sign-in provider changes. Your profile, PIN and services stay in place.")) return;
        await Manage("Updating the Windows sign-in provider…", async () =>
        {
            await Integration.Apply(remove ? "deregister" : "register");
            Notify(remove ? "Haze provider deregistered." : "Haze provider registered.");
        });
    });
}
