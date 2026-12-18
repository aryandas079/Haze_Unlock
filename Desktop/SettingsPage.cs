using System.Text.Json.Nodes;
using Microsoft.UI;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using static HazeUnlock.Project;

namespace HazeUnlock;

// The Settings page: one calm column, quiet section headings, and rows of label, description and control.
// Every change saves as it is made, with a short "Saved" note in the header.
public sealed partial class MainWindow
{
    TextBlock? savedNote;

    static TextBlock Muted(string text, double size = 12)
    {
        var note = Label(text, size);
        note.Opacity = .62;
        return note;
    }

    static Border Divider() => new() { Height = 1, Background = Hairline() };

    static Border StatusDot() => new() { Width = 8, Height = 8, CornerRadius = new CornerRadius(4), VerticalAlignment = VerticalAlignment.Center };

    // One setting: label and description on the left, the control on the right. Under 600 px the control drops below.
    static Grid SettingsRow(string title, FrameworkElement description, FrameworkElement control, FrameworkElement? leading = null)
    {
        var text = Stack(Label(title, 14, true), description);
        text.Spacing = 3;
        FrameworkElement left = leading == null ? text : Actions(leading, text);
        left.VerticalAlignment = VerticalAlignment.Center;
        control.VerticalAlignment = VerticalAlignment.Center;

        var grid = new Grid { Padding = new Thickness(0, 14, 0, 14), ColumnSpacing = 24, MinHeight = 56 };
        grid.ColumnDefinitions.Add(new ColumnDefinition());
        grid.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        grid.RowDefinitions.Add(new RowDefinition());
        grid.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        grid.Children.Add(left);
        grid.Children.Add(control);
        void Arrange(double width)
        {
            bool narrow = width < 600;
            Grid.SetColumn(left, 0); Grid.SetRow(left, 0);
            if (narrow)
            {
                grid.ColumnDefinitions[1].Width = new GridLength(0);
                Grid.SetColumn(control, 0); Grid.SetRow(control, 1);
                control.HorizontalAlignment = HorizontalAlignment.Left;
                control.Margin = new Thickness(0, 12, 0, 0);
            }
            else
            {
                grid.ColumnDefinitions[1].Width = GridLength.Auto;
                Grid.SetColumn(control, 1); Grid.SetRow(control, 0);
                control.HorizontalAlignment = HorizontalAlignment.Right;
                control.Margin = new Thickness(0);
            }
        }
        grid.SizeChanged += (_, e) => Arrange(e.NewSize.Width);
        Arrange(960);
        return grid;
    }

    // A quiet heading above one soft rounded surface holding rows separated by hairlines.
    static StackPanel SettingsSection(string heading, params UIElement[] items)
    {
        var rows = new StackPanel { Padding = new Thickness(18, 2, 18, 2) };
        for (int i = 0; i < items.Length; i++)
        {
            if (i > 0) rows.Children.Add(Divider());
            rows.Children.Add(items[i]);
        }
        var surface = new Border { Child = rows, CornerRadius = new CornerRadius(12),
            Background = new SolidColorBrush(Windows.UI.Color.FromArgb(10, 0, 0, 0)) };
        var head = Label(heading, 12, true);
        head.Opacity = .6;
        head.Margin = new Thickness(4, 0, 0, 8);
        var section = Stack(head, surface);
        section.Spacing = 0;
        return section;
    }

    // Shows "Saved" briefly after a change takes effect.
    void FlashSaved()
    {
        if (savedNote == null) return;
        savedNote.Opacity = 1;
        _ = HideSavedLater(savedNote);
    }

    static async Task HideSavedLater(TextBlock note)
    {
        await Task.Delay(1600);
        note.Opacity = 0;
    }

    async Task ShowServiceStatus(Border faceDot, TextBlock faceText, Border guardDot, TextBlock guardText)
    {
        string face = await Status();
        faceText.Text = face == "Running" ? "Running" : face == "Needs enrollment" ? "Needs setup" : "Off";
        faceDot.Background = new SolidColorBrush(face == "Running" ? Palette.Accent : Windows.UI.Color.FromArgb(255, 170, 174, 178));
        bool guard = GuardRunning();
        guardText.Text = guard ? "Running" : "Off";
        guardDot.Background = new SolidColorBrush(guard ? Palette.Accent : Windows.UI.Color.FromArgb(255, 170, 174, 178));
    }

    void Preferences()
    {
        var config = Settings();

        // Header: title, the promise, and the quiet "Saved" note.
        var title = Label("Settings", 28, true);
        var subtitle = Muted("Changes save automatically.", 13);
        savedNote = Label("Saved", 13, true);
        savedNote.Opacity = 0;
        savedNote.VerticalAlignment = VerticalAlignment.Bottom;
        var header = new Grid { Margin = new Thickness(0, 0, 0, 4) };
        header.ColumnDefinitions.Add(new ColumnDefinition());
        header.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        var titles = Stack(title, subtitle);
        titles.Spacing = 4;
        header.Children.Add(titles);
        Grid.SetColumn(savedNote, 1);
        header.Children.Add(savedNote);

        // Unlock.
        int? seconds = config.ContainsKey("timeout_seconds") && config["timeout_seconds"] == null ? null :
            config["timeout_seconds"] is JsonValue v && v.TryGetValue<int>(out var t) && t > 0 ? t : 30;
        var options = times.ToList();
        if (!options.Any(t => t.Seconds == seconds)) options.Add(($"{seconds} seconds", seconds));
        var timeout = new ComboBox { ItemsSource = options.Select(t => t.Label).ToList(),
            SelectedIndex = options.FindIndex(t => t.Seconds == seconds), Width = 200 };
        Soft(timeout);
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(timeout, "Lock Windows after you leave");
        bool timeoutReady = false;
        timeout.SelectionChanged += async (_, _) =>
        {
            if (!timeoutReady) return;
            var chosen = options[timeout.SelectedIndex];
            try
            {
                SaveTimeout(chosen.Seconds);
                bool live = await SendCommand("SET_TIMEOUT " + (chosen.Seconds?.ToString() ?? "never")) != null;
                Notify(live ? $"Lock after you leave set to {chosen.Label}." :
                    $"Lock after you leave saved as {chosen.Label}. It applies when the face service starts.");
                FlashSaved();
            }
            catch (Exception ex) { Notify("Could not save: " + ex.Message, true); }
        };
        timeoutReady = true;

        var unlockSound = SoundPickerFor("sound", config["sound"]?.ToString() ?? "default", "Unlock sound");
        var failureSound = SoundPickerFor("failure_sound", config["failure_sound"]?.ToString() ?? "none", "Failure sound");
        foreach (var picker in new[] { unlockSound, failureSound })
        {
            picker.Combo.Width = 200;
            picker.Combo.MinHeight = 38;
            picker.Combo.HorizontalAlignment = HorizontalAlignment.Right;
            picker.Combo.CornerRadius = new CornerRadius(8);
            picker.Combo.Background = Palette.PaperBrush();
            picker.Combo.BorderBrush = new SolidColorBrush(Windows.UI.Color.FromArgb(48, 0, 0, 0));
            picker.Play.Content = Icon("", 14);
            picker.Play.Width = 40;
            picker.Play.MinHeight = 38;
            picker.Play.Padding = new Thickness(0);
            picker.CustomRow.Margin = new Thickness(0, 0, 0, 14);
        }
        var unlockControls = Stack(unlockSound.Combo, unlockSound.Play);
        unlockControls.Orientation = Orientation.Horizontal;
        unlockControls.Spacing = 8;
        var failureControls = Stack(failureSound.Combo, failureSound.Play);
        failureControls.Orientation = Orientation.Horizontal;
        failureControls.Spacing = 8;

        bool brightenOn = config["auto_brighten"] is JsonValue bv && bv.TryGetValue<bool>(out var bb) && bb;
        var autoBrighten = new ToggleSwitch { IsOn = brightenOn, OnContent = "On", OffContent = "Off" };
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(autoBrighten, "Auto-brighten in low light");
        autoBrighten.Toggled += (_, _) =>
        {
            try { SaveFlag("auto_brighten", autoBrighten.IsOn); FlashSaved(); }
            catch (Exception ex) { Notify("Could not save: " + ex.Message, true); }
        };

        // How often the walk-away guard looks for you. The guard re-reads this every cycle.
        var checkChoices = new[] { (Label: "1 second", Seconds: 1), (Label: "3 seconds", Seconds: 3),
            (Label: "5 seconds", Seconds: 5), (Label: "10 seconds", Seconds: 10) };
        int savedCheck = config["check_interval_seconds"] is JsonValue ci && ci.TryGetValue<double>(out var cd) ? (int)Math.Round(cd) : 3;
        int checkIndex = Array.FindIndex(checkChoices, c => c.Seconds == savedCheck);
        if (checkIndex < 0) checkIndex = 1;
        var checkPicker = new ComboBox { ItemsSource = checkChoices.Select(c => c.Label).ToList(), SelectedIndex = checkIndex,
            Width = 200, MinHeight = 38, HorizontalAlignment = HorizontalAlignment.Right, CornerRadius = new CornerRadius(8),
            Background = Palette.PaperBrush(), BorderBrush = new SolidColorBrush(Windows.UI.Color.FromArgb(48, 0, 0, 0)) };
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(checkPicker, "Check every");
        bool checkReady = false;
        checkPicker.SelectionChanged += (_, _) =>
        {
            if (!checkReady) return;
            var chosen = checkChoices[checkPicker.SelectedIndex];
            try
            {
                SaveCheckInterval(chosen.Seconds);
                FlashSaved();
                Notify($"The guard now checks every {chosen.Label}.");
            }
            catch (Exception ex) { Notify("Could not save: " + ex.Message, true); }
        };
        checkReady = true;

        var unlockSection = SettingsSection("UNLOCK",
            SettingsRow("Lock after you leave", Muted("Lock Windows when you leave the desk. Never turns this off."), timeout),
            SettingsRow("Check every", Muted("How often the guard looks for you. Shorter checks use more camera and CPU."), checkPicker),
            SettingsRow("Unlock sound", Muted("Played when your face unlocks Windows."), unlockControls),
            unlockSound.CustomRow,
            SettingsRow("Failure sound", Muted("Played when a face check fails. Most lock screens keep it quiet."), failureControls),
            failureSound.CustomRow,
            SettingsRow("Auto-brighten in low light", Muted("Lifts a dark camera picture and brightens the lock screen so your face can be seen."), autoBrighten));

        // Appearance: swatches inline, custom colour and reset as quiet controls. The hex code is the description.
        var hex = Muted("", 12);
        var swatches = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 8 };
        var accentPicker = new ColorPicker { Color = Palette.Accent, IsAlphaEnabled = false,
            IsMoreButtonVisible = false, IsColorChannelTextInputVisible = false, IsHexInputVisible = true, Width = 300 };
        var presets = new[] { Palette.DefaultAccent, Windows.UI.Color.FromArgb(255, 18, 139, 143),
            Colors.RoyalBlue, Colors.SlateBlue, Colors.MediumVioletRed, Colors.Chocolate, Colors.DimGray };
        void UpdateAccent()
        {
            var c = accentPicker.Color;
            hex.Text = $"#{c.R:X2}{c.G:X2}{c.B:X2}";
            foreach (Button b in swatches.Children)
                b.Content = c.Equals(b.Tag) ? Icon("", 12) : null;
        }
        void SaveAccent()
        {
            try { Palette.Save(accentPicker.Color); FlashSaved(); }
            catch (Exception ex) { Notify("Could not save the colour: " + ex.Message, true); }
        }
        foreach (var color in presets)
        {
            var code = $"#{color.R:X2}{color.G:X2}{color.B:X2}";
            var b = new Button { Width = 24, Height = 24, MinWidth = 0, MinHeight = 0,
                CornerRadius = new CornerRadius(12), Padding = new Thickness(0),
                Background = new SolidColorBrush(color), BorderThickness = new Thickness(0),
                Foreground = Palette.PaperBrush(), Tag = color };
            ToolTipService.SetToolTip(b, code);
            Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(b, "Accent " + code);
            b.Click += (_, _) => accentPicker.Color = color;
            swatches.Children.Add(b);
        }
        accentPicker.ColorChanged += (_, _) => { UpdateAccent(); SaveAccent(); };
        UpdateAccent();
        var choose = new Button { Content = Icon("", 14), Width = 36, Height = 28, Padding = new Thickness(0),
            CornerRadius = new CornerRadius(6), Background = Palette.ClearBrush(),
            Flyout = new Flyout { Content = accentPicker } };
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(choose, "Custom colour");
        ToolTipService.SetToolTip(choose, "Custom colour");
        var reset = new Button { Content = Label("Reset", 13), Background = Palette.ClearBrush(), Padding = new Thickness(8, 4, 8, 4) };
        reset.Click += (_, _) => accentPicker.Color = Palette.DefaultAccent;
        var accentControls = Stack(swatches, choose, reset);
        accentControls.Orientation = Orientation.Horizontal;
        accentControls.Spacing = 8;
        var appearanceSection = SettingsSection("APPEARANCE",
            SettingsRow("Accent colour", hex, accentControls));

        // Windows.
        var windowsSection = SettingsSection("WINDOWS",
            SettingsRow("Lock screen and Spotlight", Muted("Choose your wallpaper and widgets in Windows."), Link("Personalize", "ms-settings:lockscreen")),
            SettingsRow("Sign-in animation", Muted("See the animation used during face verification."), Tool("Preview", @"ui\show_hello.py")));

        // Services: status dots and text refresh when the page opens and every few seconds while it is open.
        var faceDot = StatusDot();
        var faceText = Muted("Checking…", 12);
        var guardDot = StatusDot();
        var guardText = Muted("Checking…", 12);
        // Open on startup: Task Scheduler starts the face service and the app the moment you sign in.
        var openOnStartup = new ToggleSwitch { IsOn = AutoStart.Enabled(), OnContent = "On", OffContent = "Off" };
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(openOnStartup, "Open on startup");
        bool startupReverting = false;
        openOnStartup.Toggled += async (_, _) =>
        {
            if (startupReverting) return;
            bool want = openOnStartup.IsOn;
            openOnStartup.IsEnabled = false;
            try
            {
                bool startedNow = await Task.Run(() =>
                {
                    AutoStart.Set(want);
                    return want && AutoStart.StartServiceNow();
                });
                FlashSaved();
                Notify(want ? (startedNow ? "Haze now starts as soon as you sign in. The face service is starting now."
                                          : "Haze now starts as soon as you sign in.") :
                    "Haze will not start with Windows. Face unlock stays off after a restart until you start it.");
            }
            catch (Exception ex)
            {
                startupReverting = true;
                openOnStartup.IsOn = !want;
                startupReverting = false;
                Notify("Could not change startup: " + ex.Message, true);
            }
            finally { openOnStartup.IsEnabled = true; }
        };

        var servicesSection = SettingsSection("SERVICES",
            SettingsRow("Open on startup", Muted("Starts Haze the moment you sign in, so face unlock is ready within seconds after a restart. The app opens minimized in the taskbar."), openOnStartup),
            SettingsRow("Face service", faceText,
                ButtonFor("Restart face service", () => Manage("Restarting the face service…", RestartService)), faceDot),
            SettingsRow("Walk-away guard", guardText,
                Tool("Start guard", @"service\presence_service.py", true), guardDot));
        _ = ShowServiceStatus(faceDot, faceText, guardDot, guardText);
        var poll = new DispatcherTimer { Interval = TimeSpan.FromSeconds(4) };
        poll.Tick += async (_, _) =>
        {
            if (tab != 3) { poll.Stop(); return; }
            await ShowServiceStatus(faceDot, faceText, guardDot, guardText);
        };
        poll.Start();

        // Advanced: the sign-in provider and installation, folded away by default.
        var advanced = new Expander
        {
            Header = Label("Advanced", 14, true),
            Content = Stack(
                SettingsRow("Credential provider", Muted("Register adds Haze to Windows sign-in. Deregister removes it and keeps your saved setup."), Actions(Registration(false), Registration(true))),
                SettingsRow("Installation", Muted("Install sets up Windows integration and startup. Uninstall removes all of it, the Python components Haze installed, the log, and your saved face, PIN and settings."), Actions(Installer(false), Installer(true)))),
            IsExpanded = false, HorizontalAlignment = HorizontalAlignment.Stretch,
            HorizontalContentAlignment = HorizontalAlignment.Stretch, CornerRadius = new CornerRadius(12),
            Background = new SolidColorBrush(Windows.UI.Color.FromArgb(10, 0, 0, 0)), Margin = new Thickness(0, 4, 0, 0)
        };

        // One centred column, never wider than 720 px.
        var column = new StackPanel { Spacing = 28, MaxWidth = 720, HorizontalAlignment = HorizontalAlignment.Left };
        column.Children.Add(header);
        column.Children.Add(unlockSection);
        column.Children.Add(appearanceSection);
        column.Children.Add(windowsSection);
        column.Children.Add(servicesSection);
        column.Children.Add(SecuritySection());
        column.Children.Add(advanced);
        body.Children.Add(column);
    }
}
