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
    static readonly string[] sounds = ["Default chime", "Windows Unlock", "Windows Notify", "Chimes", "Chord", "Ding", "Tada", "Silent", "Custom WAV"];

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
        Closed += (_, _) => { timer.Stop(); StopCamera(); };
        Select(0);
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
            catch (Exception ex) { Notify(ex.Message, true); }
            finally { button.IsEnabled = true; }
        };
        return button;
    }

    void Notify(string message, bool error = false)
    {
        notice.Severity = error ? InfoBarSeverity.Error : InfoBarSeverity.Success;
        notice.Message = message;
        notice.IsOpen = true;
    }

    StackPanel Masthead(int index)
    {
        var title = Label(index == 0 ? "Home" : pages[index], 26, true);
        var panel = Stack(title);
        panel.Margin = new Thickness(0,0,0,20);
        return panel;
    }

    void ShowPage(int index)
    {
        if (tab == index) return;
        StopCamera();
        tab = index;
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

    async Task<bool> Confirm(string title, string text, string action)
    {
        var dialog = new ContentDialog { XamlRoot = Content.XamlRoot, Title = title, Content = text,
            PrimaryButtonText = action, CloseButtonText = "Cancel", DefaultButton = ContentDialogButton.Close };
        return await dialog.ShowAsync() == ContentDialogResult.Primary;
    }

    void StopCamera()
    {
        var process = camera;
        camera = null;
        if (process == null) return;
        try { if (!process.HasExited) process.Kill(entireProcessTree: true); }
        catch (InvalidOperationException) { }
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
        var number = new NumberBox { Minimum = 0, Maximum = 15, Value = 0, Width = 120,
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
        Soft(number);
        Button start = null!, test = null!;
        start = ButtonFor(enroll ? "Start setup" : "Start camera", () => Run(enroll ? "enroll" : "preview"), true);
        test = ButtonFor("Test face", () => Run("test"));
        async Task Run(string mode)
        {
            if (camera != null) return;
            if (enroll && File.Exists(FileAt(@"data\face_profile.enc")) &&
                !await Confirm("Replace your face profile?", "Your new profile will be saved after all seven steps are complete.", "Continue")) return;
            if (!double.IsFinite(number.Value) || number.Value != Math.Truncate(number.Value))
                throw new ArgumentException("Choose a whole camera number.");
            var info = new ProcessStartInfo(Python) { WorkingDirectory = Root, CreateNoWindow = true,
                UseShellExecute = false, RedirectStandardOutput = true, RedirectStandardError = true };
            info.ArgumentList.Add(FileAt(@"Desktop\camera.py"));
            info.ArgumentList.Add(mode);
            info.ArgumentList.Add(((int)number.Value).ToString());
            info.ArgumentList.Add(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.MyPictures), "Haze Unlock"));
            using var process = Process.Start(info)!;
            camera = process;
            var errors = process.StandardError.ReadToEndAsync();
            stop.IsEnabled = true;
            number.IsEnabled = false;
            start.IsEnabled = test.IsEnabled = false;
            photo.IsEnabled = mode == "preview";
            message.Text = "Starting camera…";
            updateSetup?.Invoke(0,0);
            bool done = false;
            try
            {
                // A dedicated thread reads the camera's JSON lines; the UI loop takes them one at a time.
                var lines = new System.Collections.Concurrent.BlockingCollection<string>();
                _ = Task.Run(() =>
                {
                    string? text;
                    while ((text = process.StandardOutput.ReadLine()) != null) lines.Add(text);
                    lines.CompleteAdding();
                });
                // If the camera sends nothing for 20 seconds (for example, the walk-away guard holds it), stop and say so.
                var lastLine = DateTime.UtcNow;
                string? NextLine()
                {
                    while (true)
                    {
                        if (lines.TryTake(out var next, 200)) { lastLine = DateTime.UtcNow; return next; }
                        if (lines.IsCompleted) return null;
                        if (DateTime.UtcNow - lastLine > TimeSpan.FromSeconds(20))
                            throw new TimeoutException("The camera did not send a picture. Another app or the walk-away guard may be using it.");
                    }
                }
                while (camera == process && await Task.Run(NextLine) is string line)
                {
                    if (camera != process) break;
                    var data = JsonNode.Parse(line)!;
                    message.Text = data["message"]!.ToString();
                    updateSetup?.Invoke(data["progress"]!.GetValue<double>(), data["step"]?.GetValue<int>() ?? 0);
                    done = data["done"]!.GetValue<bool>();
                    if (data["image"] is JsonNode image)
                    {
                        using var stream = new InMemoryRandomAccessStream();
                        await stream.WriteAsync(Convert.FromBase64String(image.ToString()).AsBuffer());
                        stream.Seek(0);
                        var bitmap = new BitmapImage();
                        await bitmap.SetSourceAsync(stream);
                        video.Source = bitmap;
                    }
                }
                await process.WaitForExitAsync();
                await errors;
                if (enroll && done && process.ExitCode == 0 && camera == process)
                {
                    // The service only reads the profile at startup, so reload it now.
                    try { await RestartService(); message.Text = "Face profile saved and active."; }
                    catch (Exception ex) { message.Text = "Face profile saved. Restart the face service: " + ex.Message; }
                }
                if (camera == process && !done) message.Text = "Camera unavailable. Check your Python installation and camera permissions.";
                if (camera != process) { message.Text = "Camera stopped"; updateSetup?.Invoke(0,0); }
            }
            finally
            {
                if (camera == process) StopCamera();
                video.Source = null;
                stop.IsEnabled = false;
                start.IsEnabled = test.IsEnabled = true;
                number.IsEnabled = true;
                photo.IsEnabled = false;
            }
        }
        if (!enroll)
        {
            BuildCameraStudio(surface, message, number, start, stop, photo, test);
            return;
        }
        updateSetup = BuildSetup(surface, message, number, start, stop);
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
        using var process = Start(background ? FileAt(@".venv\Scripts\pythonw.exe") : Python, script);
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

    Button Installer(bool remove) => ButtonFor(remove ? "Uninstall" : "Install", async () =>
    {
        if (camera != null) throw new InvalidOperationException("Stop the camera first.");
        if (!await Confirm(remove ? "Uninstall Haze Unlock?" : "Run the project installer?",
            remove ? "This can remove the face profile, saved credential, services and sign-in provider." :
            "The installer requests administrator access and walks you through enrollment and sign-in integration.",
            remove ? "Uninstall" : "Install")) return;
        using var process = Start("cmd.exe", remove ? "/c uninstall.bat" : "/c install.bat", true);
        await process.WaitForExitAsync();
        if (process.ExitCode != 0) Notify("Setup exited with code " + process.ExitCode, true);
    });

    Button Registration(bool remove) => ButtonFor(remove ? "Unregister" : "Register", async () =>
    {
        var dll = FileAt(@"credential_provider\FaceCredentialProvider.dll");
        if (!File.Exists(dll)) throw new FileNotFoundException("The provider DLL is missing.");
        if (!await Confirm("Change Windows sign-in integration?", "Windows will request administrator access to update the face provider.", "Continue")) return;
        using var process = Start(Path.Combine(Environment.SystemDirectory, "regsvr32.exe"),
            (remove ? "/u " : "") + "/s \"" + dll + "\"", true);
        await process.WaitForExitAsync();
        if (process.ExitCode != 0 || Registered() == remove) throw new IOException("Registration change failed.");
        Notify(remove ? "Provider unregistered." : "Provider registered.");
    });

    [DllImport("winmm.dll", CharSet = CharSet.Unicode)]
    static extern bool PlaySound(string? path, IntPtr module, uint flags);

    void Preferences()
    {
        var config = Settings();
        int? seconds = config.ContainsKey("timeout_seconds") ? config["timeout_seconds"]?.GetValue<int>() : 30;
        var options = times.ToList();
        if (!options.Any(t => t.Seconds == seconds)) options.Add(($"{seconds} seconds", seconds));
        var timeout = new ComboBox { ItemsSource = options.Select(t => t.Label).ToList(),
            SelectedIndex = options.FindIndex(t => t.Seconds == seconds), Width = 170 };
        var media = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Windows), "Media");
        string[] values = ["default", .. sounds.Skip(1).Take(6).Select(s => Path.Combine(media, s + ".wav")), "none"];
        string saved = config["sound"]?.ToString() ?? "default";
        int selected = Array.FindIndex(values, v => v.Equals(saved, StringComparison.OrdinalIgnoreCase));
        var sound = new ComboBox { ItemsSource = sounds, SelectedIndex = selected < 0 ? 8 : selected, Width = 190 };
        var custom = new TextBox { Text = selected < 0 ? saved : "", PlaceholderText = "Choose a WAV file", Width = 170 };
        var browse = ButtonFor("Browse", async () =>
        {
            var picker = new FileOpenPicker();
            WinRT.Interop.InitializeWithWindow.Initialize(picker, WinRT.Interop.WindowNative.GetWindowHandle(this));
            picker.FileTypeFilter.Add(".wav");
            var file = await picker.PickSingleFileAsync();
            if (file != null) custom.Text = file.Path;
        });
        custom.Width = double.NaN;
        var customRow = Pair(custom, browse);
        customRow.Margin = new Thickness(0, 4, 0, 0);
        void UpdateCustom() => customRow.Visibility = sound.SelectedIndex == 8 ? Visibility.Visible : Visibility.Collapsed;
        sound.SelectionChanged += (_, _) => UpdateCustom();
        UpdateCustom();
        string Choice()
        {
            var value = sound.SelectedIndex == 8 ? custom.Text.Trim() : values[sound.SelectedIndex];
            if (value != "default" && value != "none" &&
                (!Path.IsPathFullyQualified(value) || !value.EndsWith(".wav", StringComparison.OrdinalIgnoreCase) || !File.Exists(value)))
                throw new IOException("Choose an available WAV file.");
            return value;
        }
        Soft(timeout); Soft(sound); Soft(custom);
        var accentPicker = new ColorPicker { Color = Palette.Accent, IsAlphaEnabled = false,
            IsMoreButtonVisible = false, IsColorChannelTextInputVisible = false, IsHexInputVisible = true, Width = 300 };
        var save = ButtonFor("Save settings", async () =>
        {
            var choice = Choice();
            var delay = options[timeout.SelectedIndex].Seconds;
            Palette.Save(accentPicker.Color);
            Save(delay, choice);
            bool live = await SendCommand("SET_TIMEOUT " + (delay?.ToString() ?? "never")) != null;
            if (tab != 3) return;
            tab = -1;
            Select(3);
            Notify(live ? "Settings saved and applied." : "Settings saved. They apply when the face service starts.");
        }, true);
        var header = new Grid { Margin = new Thickness(0,0,0,16) };
        header.Children.Add(Label("Settings",26,true));
        save.Content = Actions(Icon("\uE74E",15), Label("Save settings",14,true));
        save.HorizontalAlignment = HorizontalAlignment.Right;
        header.Children.Add(save);
        body.Children.Insert(0, header);

        static Border Panel(UIElement content) => new() {
            Child = content, Background = Palette.PaperBrush(), CornerRadius = new CornerRadius(6), BorderBrush = Palette.SurfaceBrush(), BorderThickness = new Thickness(1),
            Padding = new Thickness(16)
        };
        static StackPanel Caption(string glyph,string text)
        {
            return Actions(Icon(glyph,16), Label(text,16,true));
        }
        static Grid Pair(FrameworkElement left, FrameworkElement right)
        {
            var grid = new Grid { ColumnSpacing = 8 };
            grid.ColumnDefinitions.Add(new ColumnDefinition());
            grid.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            Grid.SetColumn(right,1);
            grid.Children.Add(left);
            grid.Children.Add(right);
            return grid;
        }
        var play = ButtonFor("Preview", () =>
        {
            var value = Choice();
            if (value == "default") value = FileAt(@"assets\hello_verified.wav");
            if (!PlaySound(value == "none" ? null : value, IntPtr.Zero, 0x20003) && value != "none")
                throw new IOException("Could not play that sound.");
            return Task.CompletedTask;
        });
        play.Content = Actions(Icon("\uE768",12), Label("Play",13));
        play.IsEnabled = sound.SelectedIndex != 7;
        sound.SelectionChanged += (_,_) => play.IsEnabled = sound.SelectedIndex != 7;
        ToolTipService.SetToolTip(play, "Preview unlock sound");
        foreach (var combo in new[] { timeout, sound })
        {
            combo.Width = double.NaN;
            combo.MinHeight = 38;
            combo.CornerRadius = new CornerRadius(5);
            combo.Background = Palette.PaperBrush();
            combo.BorderBrush = new SolidColorBrush(Windows.UI.Color.FromArgb(48,0,0,0));
            combo.HorizontalAlignment = HorizontalAlignment.Stretch;
        }
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(timeout, "Lock Windows after you leave");
        var lockGroup = Stack(Label("Lock Windows after you leave",14,true), timeout);
        play.MinHeight = 38;
        var soundGroup = Stack(Label("Unlock sound",14,true), Pair(sound, play), customRow);
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(sound, "Unlock sound");
        var security = Stack(Caption("\uE72E","Lock and unlock"), lockGroup, soundGroup);
        security.Spacing = 18;

        var tint = Palette.AccentBrush();
        var hex = Label("",13);
        var accentTitle = Label("Accent colour",15,true);
        var sample = new Border { CornerRadius = new CornerRadius(5), Background = tint,
            Padding = new Thickness(14,12,14,12), Child = Pair(accentTitle,hex) };
        var swatches = new Grid();
        var presets = new[] { Palette.DefaultAccent, Windows.UI.Color.FromArgb(255,18,139,143),
            Colors.RoyalBlue, Colors.SlateBlue, Colors.MediumVioletRed, Colors.Chocolate, Colors.DimGray };
        void UpdateAccent()
        {
            var c = accentPicker.Color;
            tint.Color = c;
            static double Linear(double channel) => channel <= .04045 ? channel / 12.92 : Math.Pow((channel + .055) / 1.055, 2.4);
            var luminance = .2126 * Linear(c.R / 255d) + .7152 * Linear(c.G / 255d) + .0722 * Linear(c.B / 255d);
            accentTitle.Foreground = hex.Foreground = luminance > .179 ? Palette.InkBrush() : Palette.PaperBrush();
            hex.Text = $"#{c.R:X2}{c.G:X2}{c.B:X2}";
            foreach (Button b in swatches.Children)
                b.Content = c.Equals(b.Tag) ? Icon("\uE73E",14) : null;
        }
        foreach (var color in presets)
        {
            var brush = new SolidColorBrush(color);
            var b = new Button { Width = 28, Height = 28, MinWidth = 0, MinHeight = 0,
                CornerRadius = new CornerRadius(5), Padding = new Thickness(0), Background = brush,
                BorderThickness = new Thickness(0), Foreground = Palette.PaperBrush(), Tag = color };
            var code = $"#{color.R:X2}{color.G:X2}{color.B:X2}";
            ToolTipService.SetToolTip(b, code);
            Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(b, "Accent " + code);
            b.Click += (_,_) => accentPicker.Color = color;
            b.HorizontalAlignment = HorizontalAlignment.Center;
            swatches.ColumnDefinitions.Add(new ColumnDefinition());
            Grid.SetColumn(b, swatches.Children.Count);
            swatches.Children.Add(b);
        }
        accentPicker.ColorChanged += (_,_) => UpdateAccent();
        UpdateAccent();
        var choose = new Button { Content = Actions(Icon("\uE790"),Label("Custom colour")), CornerRadius = new CornerRadius(5),
            Flyout = new Flyout { Content = accentPicker } };
        var reset = ButtonFor("Reset", () => { accentPicker.Color = Palette.DefaultAccent; return Task.CompletedTask; });
        reset.Content = Actions(Icon("\uE72C",13), Label("Reset"));
        reset.Background = Palette.ClearBrush();
        var appearance = Stack(Caption("\uE771","Appearance"), sample, swatches, Pair(choose,reset));
        appearance.Spacing = 14;
        var cards = new Grid { ColumnSpacing = 16 };
        cards.ColumnDefinitions.Add(new ColumnDefinition());
        cards.ColumnDefinitions.Add(new ColumnDefinition());
        var right = Panel(appearance);
        Grid.SetColumn(right,1);
        cards.Children.Add(Panel(security));
        cards.Children.Add(right);
        body.Children.Add(cards);

        var heading = Label("Windows integration",17,true);
        heading.Margin = new Thickness(0,18,0,10);
        body.Children.Add(heading);
        static Grid Integration(string glyph, string name, string note, Button action)
        {
            action.MinWidth = 110;
            var description = Label(note,13);
            description.Opacity = .7;
            var text = Stack(Label(name,14,true), description);
            text.Spacing = 2;
            var icon = new Border { Width = 34, Height = 34, Background = Palette.ClearBrush(),
                CornerRadius = new CornerRadius(10), Child = Icon(glyph) };
            return Pair(Actions(icon,text),action);
        }
        var windows = Stack(
            Integration("\uE91B","Lock screen and Spotlight","Choose your wallpaper and widgets in Windows.", Link("Personalize","ms-settings:lockscreen")),
            new Border { Height = 1, Background = Palette.SurfaceBrush(), Margin = new Thickness(0,4,0,4) },
            Integration("\uE7F4","Sign-in animation","See the animation used during face verification.", Tool("Preview",@"ui\show_hello.py")));
        body.Children.Add(Panel(windows));
        var tools = Stack(
            Pair(Label("Background services",14,true), Actions(ButtonFor("Restart face service", RestartService), Tool("Start guard", @"service\presence_service.py", true))),
            Pair(Label("Credential provider",14,true), Actions(Registration(false), Registration(true))),
            Pair(Label("Installation",14,true), Actions(Installer(false), Installer(true))));
        tools.Spacing = 12;
        body.Children.Add(new Expander { Header = Actions(Icon("\uE713"), Label("Advanced",14,true), new TextBlock {
                Text = "Services and installation", FontSize = 13, Opacity = .65, VerticalAlignment = VerticalAlignment.Center }),
            Content = tools, HorizontalAlignment = HorizontalAlignment.Stretch, HorizontalContentAlignment = HorizontalAlignment.Stretch,
            Margin = new Thickness(0,12,0,0), CornerRadius = new CornerRadius(5), Background = Palette.PaperBrush() });

    }

    // Stops the running face service, if any, and starts it again so it loads the saved profile.
    async Task RestartService()
    {
        var pythonw = FileAt(@".venv\Scripts\pythonw.exe");
        if (!File.Exists(pythonw)) throw new FileNotFoundException("Run the installer to prepare Python first.");
        if (await SendCommand("RESTART") != null)
            for (int i = 0; i < 20 && await Status() != "Offline"; i++) await Task.Delay(250);
        using var process = Start(pythonw, @"service\face_service.py");
        // Loading the face models takes several seconds, so wait for the pipe instead of a fixed delay.
        string state = "Offline";
        for (int i = 0; i < 40 && state == "Offline" && !process.HasExited; i++)
        {
            await Task.Delay(500);
            state = await Status();
        }
        if (process.HasExited) throw new IOException("The service exited. Check the installation.");
        if (state == "Offline") throw new IOException("The face service did not start within 20 seconds. Open the service log.");
        Notify("Face service restarted with the saved profile.");
    }

    void About() => body.Children.Add(new AboutView());
}







