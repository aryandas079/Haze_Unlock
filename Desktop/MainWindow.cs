using Microsoft.UI;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Media.Imaging;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Runtime.InteropServices.WindowsRuntime;
using System.Text.Json.Nodes;
using Windows.Storage.Streams;
using Windows.Storage.Pickers;
using Windows.System;
using static HazeUnlock.Project;

namespace HazeUnlock;

public sealed partial class MainWindow : Window
{
    static readonly string[] pages = ["Overview", "Face setup", "Camera", "Settings", "About"];
    static readonly string[] tabLabels = ["Home", "Setup", "Camera", "Settings", "About"];
    static readonly string[] glyphs = ["", "", "", "", ""];
    static readonly (string Label, int? Seconds)[] times = [
        ("30 seconds",30), ("1 minute",60), ("2 minutes",120), ("5 minutes",300),
        ("10 minutes",600), ("30 minutes",1800), ("1 hour",3600), ("Never",null)];

    System.Action? resizePreview;
    readonly StackPanel body = new() { HorizontalAlignment = HorizontalAlignment.Stretch, Padding = new Thickness(40, 36, 40, 32) };
    readonly InfoBar notice = new() { IsClosable = true };
    readonly ScrollViewer scroll = new()
    {
        HorizontalScrollMode = ScrollMode.Disabled,
        HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled,
        VerticalScrollBarVisibility = ScrollBarVisibility.Auto
    };
    readonly StackPanel tabBar = new() { Spacing = 6 };
    readonly Button[] tabButtons = new Button[5];
    readonly TextBlock[] tabTexts = new TextBlock[5];
    readonly DispatcherTimer timer = new() { Interval = TimeSpan.FromSeconds(5) };
    TextBlock daemon = Label("Checking…"), guard = Label("Checking…"), provider = Label("Checking…"),
        profile = Label("Checking…"), credentials = Label("Checking…");
    TextBlock verdict = Label("Checking…"), verdictNote = Label("");
    readonly List<(TextBlock Value, Border Dot)> checks = new();
    static SolidColorBrush Tint(byte opacity)
    {
        var c = Palette.Accent;
        return new(Windows.UI.Color.FromArgb(opacity, c.R, c.G, c.B));
    }

    Process? camera;
    int tab = -1;
    bool updating;

    [DllImport("user32.dll")]
    static extern uint GetDpiForWindow(IntPtr window);

    static Image Logo(double size) => new()
    {
        Width = size, Height = size, UseLayoutRounding = true,
        Source = new BitmapImage(new Uri(Path.Combine(AppContext.BaseDirectory, "Assets", "HazeUnlock.png")))
    };

    public MainWindow()
    {
        Title = "Haze Unlock";
        Palette.Load();
        AppWindow.SetIcon(Path.Combine(AppContext.BaseDirectory, "Assets", "HazeUnlock.ico"));
        var scale = GetDpiForWindow(WinRT.Interop.WindowNative.GetWindowHandle(this)) / 96.0;
        var area = Microsoft.UI.Windowing.DisplayArea.GetFromWindowId(AppWindow.Id,
            Microsoft.UI.Windowing.DisplayAreaFallback.Primary).WorkArea;
        // Allow for the invisible resize borders around the visible launch frame.
        int minWidth = Math.Min((int)Math.Round(800 * scale), area.Width);
        int minHeight = Math.Min((int)Math.Round(600 * scale), area.Height);
        int launchWidth = Math.Min((int)Math.Round(1092 * scale), area.Width);
        int launchHeight = Math.Min((int)Math.Round(710 * scale), area.Height);
        AppWindow.Resize(new Windows.Graphics.SizeInt32(launchWidth, launchHeight));
        AppWindow.Move(new Windows.Graphics.PointInt32(
            area.X + (area.Width - launchWidth) / 2, area.Y + (area.Height - launchHeight) / 2));
        // The window system enforces the minimum natively, so resizing stays smooth (no per-frame correction).
        if (AppWindow.Presenter is Microsoft.UI.Windowing.OverlappedPresenter presenter)
        {
            presenter.PreferredMinimumWidth = minWidth;
            presenter.PreferredMinimumHeight = minHeight;
        }

        var footer = new StackPanel { Spacing = 6 };
        for (int i = 0; i < pages.Length; i++)
            (i < 3 ? tabBar : footer).Children.Add(TabFor(i));
        var root = new Grid { Background = Palette.PaperBrush() };
        root.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        root.ColumnDefinitions.Add(new ColumnDefinition());
        var rail = new Grid { Background = new SolidColorBrush(Windows.UI.Color.FromArgb(255,244,245,246)), BorderBrush = Palette.SurfaceBrush(), BorderThickness = new Thickness(0,0,1,0), Padding = new Thickness(8, 18, 8, 14) };
        rail.RowDefinitions.Add(new RowDefinition());
        rail.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        rail.Children.Add(new ScrollViewer { Content = tabBar, VerticalScrollBarVisibility = ScrollBarVisibility.Hidden });
        Grid.SetRow(footer, 1);
        rail.Children.Add(footer);
        root.Children.Add(rail);
        Grid.SetColumn(scroll, 1);
        root.Children.Add(scroll);
        scroll.Background = Palette.PaperBrush();
        scroll.HorizontalContentAlignment = HorizontalAlignment.Stretch;
        scroll.Content = body;
        root.SizeChanged += (_, e) =>
        {
            bool small = e.NewSize.Width < 944;
            foreach (var label in tabTexts) label.Visibility = small ? Visibility.Collapsed : Visibility.Visible;
            foreach (var button in tabButtons) button.Width = small ? 44 : 152;
        };
        scroll.SizeChanged += (_, e) =>
        {
            double gap = e.NewSize.Width < 760 ? 20 : 28;
            body.Padding = new Thickness(gap, 26, gap, 20);
            resizePreview?.Invoke();
        };
        root.RequestedTheme = ElementTheme.Light;
        Content = root;
        timer.Tick += async (_, _) => await Refresh();
        AppWindow.Closing += (_, e) =>
        {
            if (!managing) return;
            e.Cancel = true;
            notice.Message = "Please wait for setup to finish before closing Haze.";
        };
        Closed += (_, _) => { timer.Stop(); StopCamera(true); };
        Select(Environment.GetCommandLineArgs() switch
        {
            [_, "--setup"] => 1,
            [_, "--settings"] => 3,
            _ => 0
        });
        timer.Start();
    }

    // The app's only colours: black, white and the user's accent. Every theme key maps onto one of them.
    static Brush Res(string key) => key switch
    {
        "AccentFillColorDefaultBrush" or "AccentTextFillColorPrimaryBrush" => Palette.AccentBrush(),
        "TextFillColorSecondaryBrush" => Palette.InkBrush(),
        "CardStrokeColorDefaultBrush" or "DividerStrokeColorDefaultBrush" => Palette.ClearBrush(),
        "CardBackgroundFillColorDefaultBrush" or "CardBackgroundFillColorSecondaryBrush" => Palette.SurfaceBrush(),
        _ => Palette.PaperBrush()
    };

    static FontIcon Icon(string glyph, double size = 16) => new()
    {
        Glyph = glyph, FontSize = size, UseLayoutRounding = true,
        FontFamily = new FontFamily("Segoe Fluent Icons, Segoe MDL2 Assets")
    };

    static TextBlock Label(string text, double size = 14, bool semibold = false) => new()
    {
        Text = text, FontSize = size, TextWrapping = TextWrapping.Wrap, UseLayoutRounding = true,
        FontWeight = semibold ? Microsoft.UI.Text.FontWeights.SemiBold : Microsoft.UI.Text.FontWeights.Normal,
        VerticalAlignment = VerticalAlignment.Center
    };

    // Input controls keep their function but lose the dark outline, sitting on a soft tint instead.
    static T Soft<T>(T control) where T : Control
    {
        control.BorderBrush = Palette.ClearBrush();
        control.Background = Palette.SurfaceBrush();
        return control;
    }

    static StackPanel Stack(params UIElement[] elements)
    {
        var panel = new StackPanel { Spacing = 6 };
        foreach (var element in elements) panel.Children.Add(element);
        return panel;
    }

    static StackPanel Actions(params UIElement[] elements)
    {
        var panel = Stack(elements);
        panel.Orientation = Orientation.Horizontal;
        panel.Spacing = 10;
        return panel;
    }

    Button TabFor(int index)
    {
        var text = tabTexts[index] = Label(tabLabels[index], 14);
        text.TextAlignment = TextAlignment.Center;
        var button = tabButtons[index] = new Button {
            Content = Actions(Icon(glyphs[index], 17), text), Width = 152,
            Padding = new Thickness(12,10,0,10), HorizontalContentAlignment = HorizontalAlignment.Left,
            CornerRadius = new CornerRadius(5), BorderThickness = new Thickness(3,0,0,0)
        };
        ToolTipService.SetToolTip(button, pages[index]);
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(button, tabLabels[index]);
        button.Click += (_, _) => Select(index);
        return button;
    }

    void Select(int index)
    {
        for (int i = 0; i < pages.Length; i++)
        {
            bool on = i == index;
            tabButtons[i].Background = on ? Palette.PaperBrush() : new SolidColorBrush(Colors.Transparent);
            tabButtons[i].BorderBrush = on ? Palette.AccentBrush() : Palette.ClearBrush();
            tabTexts[i].FontWeight = on ? Microsoft.UI.Text.FontWeights.SemiBold : Microsoft.UI.Text.FontWeights.Normal;
        }
        ShowPage(index);
    }

    Button ButtonFor(string name, Func<Task> action, bool accent = false)
    {
        // Primary buttons are solid black; secondary ones are a soft tint. No outlines, rounded edges.
        var button = new Button
        {
            Content = name, CornerRadius = new CornerRadius(5), Padding = new Thickness(14, 7, 14, 7),
            MinHeight = 34, BorderThickness = new Thickness(0), BorderBrush = Palette.ClearBrush(),
            Background = accent ? Palette.InkBrush() : Palette.SurfaceBrush(),
            Foreground = accent ? Palette.PaperBrush() : Palette.InkBrush()
        };
        button.Click += async (_, _) =>
        {
            notice.IsOpen = false;
            button.IsEnabled = false;
            try { await action(); }
            catch (Exception ex)
            {
                // The notice sits at the top of the page; bring it into view so the error is never hidden.
                Notify(ex.Message, true);
                scroll.ChangeView(0, 0, null, true);
            }
            finally
            {
                button.IsEnabled = true;
                if (tab == 1 && camera == null) updateGuide?.Invoke();
            }
        };
        return button;
    }

    void Notify(string message, bool error = false)
    {
        notice.Severity = error ? InfoBarSeverity.Error : InfoBarSeverity.Success;
        notice.Message = message;
        notice.IsOpen = true;
        scroll.ChangeView(0, 0, null, true);
    }

    Button? prepareButton;

    StackPanel Masthead(int index)
    {
        var title = Label(index == 0 ? "Home" : pages[index], 26, true);
        var panel = Stack(title);
        if (index == 1)
        {
            var header = new Grid();
            panel.Children.Clear();
            header.Children.Add(title);
            prepareButton = ButtonFor("Prepare components", Prepare);
            prepareButton.Background = Palette.ClearBrush();
            var reset = ButtonFor("Start over", ResetSetup);
            reset.Content = Actions(Icon("\uE72C",14), Label("Start over"));
            ToolTipService.SetToolTip(reset, "Set up from the beginning");
            var tools = Actions(prepareButton, reset);
            tools.HorizontalAlignment = HorizontalAlignment.Right;
            header.Children.Add(tools);
            panel.Children.Add(header);
        }
        panel.Margin = new Thickness(0,0,0,20);
        return panel;
    }

    void ShowPage(int index)
    {
        if (tab == index) return;
        StopCamera();
        tab = index;
        updateGuide = null;
        startEnrollment = null;
        resizePreview = null;
        body.Children.Clear();
        notice.IsOpen = false;
        if (index != 3) body.Children.Add(Masthead(index));
        body.Children.Add(notice);
        scroll.ChangeView(0, 0, null, true);
        try
        {
            switch (index)
            {
                case 0: Dashboard(); break;
                case 1: CameraPage(true); break;
                case 2: CameraPage(false); break;
                case 3: Preferences(); break;
                case 4: About(); break;
            }
        }
        catch (Exception ex) { Notify(ex.Message, true); }
        _ = Refresh();
    }

    Task Navigate(int index)
    {
        Select(index);
        return Task.CompletedTask;
    }

    async Task<bool> Confirm(string title, string text, string action, string? details = null)
    {
        // If the dialog cannot be created or shown, say so on the page instead of leaving the button waiting.
        try
        {
            var dialog = new ContentDialog { XamlRoot = Content?.XamlRoot ?? throw new InvalidOperationException("The window is not ready yet. Try again."),
                Title = details == null ? title : WithInfo(title, details, 19), Content = text,
                PrimaryButtonText = action, CloseButtonText = "Cancel", DefaultButton = ContentDialogButton.Close };
            return await dialog.ShowAsync() == ContentDialogResult.Primary;
        }
        catch (Exception ex) when (ex is not OperationCanceledException)
        {
            Notify("Could not open the confirmation: " + ex.Message, true);
            scroll.ChangeView(0, 0, null, true);
            return false;
        }
    }

    void StopCamera(bool closing = false)
    {
        var process = camera;
        camera = null;
        if (process == null) return;
        void StopWorker()
        {
            try { if (!process.HasExited) process.Kill(entireProcessTree: true); }
            catch (InvalidOperationException) { }
            catch (System.ComponentModel.Win32Exception) { }
        }
        if (closing) StopWorker();
        else _ = Task.Run(StopWorker);
    }

    void CameraPage(bool enroll)
    {
        var message = Label(enroll ? "Follow seven prompts to capture your face from different angles." : "Start a preview or test your enrolled face locally.");
        message.TextAlignment = TextAlignment.Center;
        message.Margin = new Thickness(0);
        var video = new Image { Stretch = enroll ? Stretch.UniformToFill : Stretch.Uniform };
        // Enrollment uses a round preview with an accent ring; the camera page keeps its wide panel.
        var surface = new Grid { Width = enroll ? 300 : double.NaN, Height = enroll ? 300 : 292,
            CornerRadius = new CornerRadius(enroll ? 150 : 28), Background = new SolidColorBrush(Colors.Black) };
        surface.Children.Add(video);
        Action<double,int>? updateSetup = null;
        Action<bool>? showCapture = null;
        var number = enroll ? null : new NumberBox { Minimum = 0, Maximum = 15, Value = CameraIndex, Width = 120,
            SpinButtonPlacementMode = NumberBoxSpinButtonPlacementMode.Inline };
        var stop = ButtonFor("Stop", () => { StopCamera(); return Task.CompletedTask; });
        stop.IsEnabled = false;
        var photo = ButtonFor("Take photo", () =>
        {
            Directory.CreateDirectory(FileAt("data"));
            File.WriteAllText(FileAt(@"data\capture.request"), "1");
            message.Text = "Taking photo…";
            return Task.CompletedTask;
        });
        photo.IsEnabled = false;
        if (number != null) Soft(number);
        Button start = null!, test = null!;
        start = ButtonFor(enroll ? "Start setup" : "Start camera", () => Run(enroll ? "enroll" : "preview"), true);
        test = ButtonFor("Test face", () => Run("test"));
        async Task Run(string mode)
        {
            if (camera != null || managing) return;
            if (!File.Exists(Python)) throw new IOException("Choose Prepare components in Setup to install the camera tools.");
            if (enroll && File.Exists(FileAt(@"data\face_profile.enc")) &&
                !await Confirm("Replace your face profile?", "Your new profile will be saved after all seven steps are complete.", "Continue")) return;
            double selected = number?.Value ?? CameraIndex;
            if (!double.IsFinite(selected) || selected != Math.Truncate(selected))
                throw new ArgumentException("Choose a whole camera number.");
            var index = (int)selected;
            using var lease = new Mutex(false, @"Global\HazeUnlockCamera", out bool available);
            if (!available) throw new IOException("Another Haze window is using the camera.");
            if (Mutex.TryOpenExisting(@"Local\HazeUnlockSetup", out var setup))
            {
                setup.Dispose();
                throw new IOException("Wait for setup to finish before using the camera.");
            }
            var info = new ProcessStartInfo(Python) { WorkingDirectory = Root, CreateNoWindow = true,
                UseShellExecute = false, RedirectStandardOutput = true, RedirectStandardError = true };
            info.Environment["PYTHONUTF8"] = "1";
            info.ArgumentList.Add(FileAt(@"Desktop\camera.py"));
            info.ArgumentList.Add(mode);
            info.ArgumentList.Add(index.ToString());
            info.ArgumentList.Add(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.MyPictures), "Haze Unlock"));
            using var process = Process.Start(info)!;
            camera = process;
            var errors = process.StandardError.ReadToEndAsync();
            stop.IsEnabled = true;
            if (number != null) number.IsEnabled = false;
            start.IsEnabled = test.IsEnabled = false;
            photo.IsEnabled = mode == "preview";
            message.Text = "Starting camera…";
            updateSetup?.Invoke(0,0);
            bool done = false;
            try
            {
                showCapture?.Invoke(true);
                await foreach (var data in CameraFrames(process))
                {
                    if (camera != process) break;
                    var text = data["message"]!.ToString();
                    if (message.Text != text) message.Text = text;
                    updateSetup?.Invoke(data["progress"]!.GetValue<double>(), data["step"]?.GetValue<int>() ?? 0);
                    done = data["done"]!.GetValue<bool>();
                    if (data["image"] is JsonNode image)
                    {
                        using var stream = new InMemoryRandomAccessStream();
                        await stream.WriteAsync(Convert.FromBase64String(image.ToString()).AsBuffer());
                        stream.Seek(0);
                        var bitmap = new BitmapImage();
                        await bitmap.SetSourceAsync(stream);
                        if (camera == process) video.Source = bitmap;
                    }
                }
                await process.WaitForExitAsync();
                await errors;
                if (camera != process) { message.Text = "Camera stopped"; updateSetup?.Invoke(0,0); return; }
                if (!done || process.ExitCode != 0)
                    throw new IOException(done ? message.Text : "Camera stopped unexpectedly. Check camera access and the selected device.");
                if (enroll)
                {
                    SaveCamera(index);
                    lease.Dispose();
                    video.Source = null;
                    stop.Visibility = Visibility.Collapsed;
                    message.Text = "Capture complete";
                    await PlayFaceFinish(surface, () => camera == process, message);
                    if (camera != process) return;
                    camera = null;
                    showCapture?.Invoke(false);
                    await FaceSaved();
                }
            }
            catch (TimeoutException) when (camera == process)
            {
                message.Text = "Camera timed out.";
                throw new IOException("The camera did not respond. Close other camera apps and check camera permissions.");
            }
            catch (Exception) when (camera != process && !done) { message.Text = "Camera stopped"; }
            finally
            {
                if (camera == process)
                {
                    camera = null;
                    if (!process.HasExited) await Task.Run(() => process.Kill(true));
                }
                video.Source = null;
                stop.IsEnabled = false;
                start.IsEnabled = test.IsEnabled = true;
                if (number != null) number.IsEnabled = true;
                showCapture?.Invoke(false);
                photo.IsEnabled = false;
            }
        }
        if (!enroll)
        {
            BuildCameraStudio(surface, message, number!, start, stop, photo, test);
            return;
        }
        startEnrollment = () => Run("enroll");
        (updateSetup, showCapture) = BuildSetup(surface, message, start, stop);
    }

    Button Link(string caption, string uri) => ButtonFor(caption, async () =>
    {
        if (!await Launcher.LaunchUriAsync(new Uri(uri))) throw new IOException("Windows could not open this link.");
    });

    Button Tool(string caption, string script, bool background = false) => ButtonFor(caption, async () =>
    {
        if (camera != null) throw new InvalidOperationException("Stop the camera first.");
        if (!File.Exists(Python)) throw new FileNotFoundException("Run the installer to prepare Python first.");
        if (script == @"service\face_service.py" && await Status() != "Offline")
            throw new InvalidOperationException("The face service is already responding.");
        if (script == @"service\presence_service.py" && GuardRunning())
            throw new InvalidOperationException("The guard is already running.");
        using var process = Start(FileAt(@".venv\Scripts\pythonw.exe"), $"\"{FileAt(script)}\"");
        if (background)
        {
            await Task.Delay(1500);
            if (process.HasExited) throw new IOException("The service exited. Check the installation.");
            Notify("Service launched. Check Overview for its status.");
        }
        else
        {
            await process.WaitForExitAsync();
            if (process.ExitCode != 0) Notify("The tool exited before completing.", true);
        }
    });

    [DllImport("winmm.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    static extern bool PlaySound(string? path, IntPtr module, uint flags);

    // Stops the running face service, if any, and starts it again so it loads the saved profile.
    async Task RestartService()
    {
        var pythonw = FileAt(@".venv\Scripts\pythonw.exe");
        if (!File.Exists(pythonw)) throw new FileNotFoundException("Run the installer to prepare Python first.");
        if (camera != null) throw new IOException("Stop the camera first.");
        await SendCommand("RESTART", 350);
        for (int i = 0; i < 12 && await Status(150) != "Offline"; i++) await Task.Delay(150);
        using var process = Start(pythonw, $"\"{FileAt(@"service\face_service.py")}\"");
        // Loading the face models takes several seconds, so wait for the pipe instead of a fixed delay.
        string state = "Offline";
        for (int i = 0; i < 30 && state == "Offline" && !process.HasExited; i++)
        {
            await Task.Delay(400);
            state = await Status(250);
        }
        if (process.HasExited) throw new IOException("The service exited. Check the installation.");
        if (state == "Offline") throw new IOException("The face service did not start within 20 seconds. Open the service log.");
        if (state != "Running") throw new IOException($"Face service status is {state}. Check your profile in Setup.");
        Notify("Face service restarted with the saved profile.");
    }

    void About() => body.Children.Add(new AboutView());
}







