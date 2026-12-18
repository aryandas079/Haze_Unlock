using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using Windows.Storage.Pickers;
using static HazeUnlock.Project;

namespace HazeUnlock;

// Windows sounds offered in the Settings pickers. Must match SOUND_NAMES in service\sound_config.py.
// Only files that exist on this PC are listed, so a missing file never appears.
public sealed partial class MainWindow
{
    // (file name in C:\Windows\Media, label shown in the app). Labels are plain descriptions, not the file names.
    static readonly (string File, string Label)[] SoundNames =
    [
        ("Windows Unlock", "Open Door"), ("Windows Logon", "Welcome"),
        ("Windows Notify System Generic", "Soft Tap"), ("Windows Notify Calendar", "Bell"),
        ("Windows Notify Messaging", "Bubble"), ("Windows Background", "Pulse"),
        ("Windows Proximity Notification", "Glow"), ("Windows Message Nudge", "Nudge"),
        ("Chimes", "Wind Chimes"), ("Chord", "Harmony"), ("Ding", "Ping"), ("Tada", "Fanfare"),
        ("Speech On", "Rise"), ("Alarm01", "Sunrise"), ("Ring01", "Echo"),
    ];

    static List<(string Label, string Value)> SoundChoicesFor()
    {
        var media = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Windows), "Media");
        var list = new List<(string Label, string Value)> { ("Haze Chime", "default") };
        foreach (var (file, label) in SoundNames)
        {
            var path = Path.Combine(media, file + ".wav");
            if (File.Exists(path)) list.Add((label, path));
        }
        list.Add(("Silent", "none"));
        list.Add(("Custom sound", "custom"));
        return list;
    }

    sealed class SoundPicker
    {
        public ComboBox Combo = null!;
        public TextBox Custom = null!;
        public Grid CustomRow = null!;
        public Button Play = null!;
        public List<(string Label, string Value)> Choices = [];

        // The value to save or play. Custom WAV returns the typed path, checked before use.
        public string Value()
        {
            var item = Choices[Combo.SelectedIndex].Value;
            var value = item == "custom" ? Custom.Text.Trim() : item;
            if (value != "default" && value != "none" &&
                (!Path.IsPathFullyQualified(value) || !value.EndsWith(".wav", StringComparison.OrdinalIgnoreCase) || !File.Exists(value)))
                throw new IOException("Choose an available WAV file.");
            return value;
        }
    }

    static Grid SoundRow(FrameworkElement left, FrameworkElement right)
    {
        var grid = new Grid { ColumnSpacing = 8 };
        grid.ColumnDefinitions.Add(new ColumnDefinition());
        grid.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        Grid.SetColumn(right, 1);
        grid.Children.Add(left);
        grid.Children.Add(right);
        return grid;
    }

    SoundPicker SoundPickerFor(string key, string saved, string automationName)
    {
        bool ready = false;
        var choices = SoundChoicesFor();
        int index = choices.FindIndex(c => c.Value.Equals(saved, StringComparison.OrdinalIgnoreCase));
        bool isCustom = index < 0;
        if (isCustom) index = choices.Count - 1;
        var picker = new SoundPicker { Choices = choices };
        picker.Combo = new ComboBox { ItemsSource = choices.Select(c => c.Label).ToList(), SelectedIndex = index, Width = 190 };
        picker.Custom = new TextBox { Text = isCustom ? saved : "", PlaceholderText = "Choose a WAV file", Width = double.NaN };
        var browse = ButtonFor("Browse", async () =>
        {
            var dialog = new FileOpenPicker();
            WinRT.Interop.InitializeWithWindow.Initialize(dialog, WinRT.Interop.WindowNative.GetWindowHandle(this));
            dialog.FileTypeFilter.Add(".wav");
            var file = await dialog.PickSingleFileAsync();
            if (file != null) picker.Custom.Text = file.Path;
        });
        picker.CustomRow = SoundRow(picker.Custom, browse);
        picker.CustomRow.Margin = new Thickness(0, 4, 0, 0);
        void UpdateCustom() => picker.CustomRow.Visibility =
            choices[picker.Combo.SelectedIndex].Value == "custom" ? Visibility.Visible : Visibility.Collapsed;
        picker.Play = ButtonFor("Preview", () =>
        {
            var value = picker.Value();
            if (value == "default") value = FileAt(@"assets\hello_verified.wav");
            // Stop any preview that is still playing, so the newest choice is the one heard.
            PlaySound(null, IntPtr.Zero, 0);
            if (value == "none") return Task.CompletedTask;
            if (!File.Exists(value))
                throw new IOException($"That sound file is missing: {Path.GetFileName(value)}. Choose another sound.");
            // SND_FILENAME | SND_ASYNC | SND_NODEFAULT: play the file from disk, return at once, never fall back to a default beep.
            if (!PlaySound(value, IntPtr.Zero, 0x20003))
                throw new IOException($"Windows could not play that sound (error {System.Runtime.InteropServices.Marshal.GetLastWin32Error()}).");
            return Task.CompletedTask;
        });
        picker.Play.Content = Actions(Icon("", 12), Label("Play", 13));
        picker.Play.MinHeight = 38;
        ToolTipService.SetToolTip(picker.Play, "Preview " + automationName.ToLowerInvariant());
        void UpdatePlay() => picker.Play.IsEnabled = choices[picker.Combo.SelectedIndex].Value != "none";
        // Choosing a sound saves it straight away, so the unlock uses it and it survives restarts.
        void PersistChoice()
        {
            try
            {
                var value = picker.Value();
                SaveSound(key, value);
                Notify($"{automationName} set to {choices[picker.Combo.SelectedIndex].Label}.");
            }
            catch (Exception ex) { Notify(ex.Message, true); }
        }
        picker.Combo.SelectionChanged += (_, _) => { UpdateCustom(); UpdatePlay(); if (ready) PersistChoice(); };
        UpdateCustom();
        UpdatePlay();
        ready = true;
        Soft(picker.Combo);
        Soft(picker.Custom);
        picker.Combo.Width = double.NaN;
        picker.Combo.MinHeight = 38;
        picker.Combo.CornerRadius = new CornerRadius(5);
        picker.Combo.Background = Palette.PaperBrush();
        picker.Combo.BorderBrush = new SolidColorBrush(Windows.UI.Color.FromArgb(48, 0, 0, 0));
        picker.Combo.HorizontalAlignment = HorizontalAlignment.Stretch;
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(picker.Combo, automationName);
        return picker;
    }
}
