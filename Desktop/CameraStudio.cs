using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using System.Diagnostics;

namespace HazeUnlock;

// The Camera tab: one centred column. A 16:9 stage is the hero; status and camera chips sit on it,
// a floating control pill sits at its bottom, and two quiet links sit below.
public sealed partial class MainWindow
{
    void BuildCameraStudio(Grid surface, TextBlock message, NumberBox number, Button start,
        Button stop, Button photo, Button test)
    {
        // Title and one muted line.
        var subtitle = Muted("Preview your camera, or check your face against your saved profile.", 13);
        var header = subtitle;

        // The stage: a fixed 16:9 box that never changes shape. The picture fills it.
        surface.Background = new SolidColorBrush(Windows.UI.Color.FromArgb(255, 236, 238, 240));
        surface.CornerRadius = new CornerRadius(16);
        surface.HorizontalAlignment = HorizontalAlignment.Stretch;
        void FitStage()
        {
            if (surface.ActualWidth <= 0) return;
            surface.Height = Math.Max(200, Math.Round(surface.ActualWidth * 9 / 16));
        }
        resizePreview = FitStage;
        surface.SizeChanged += (_, _) => FitStage();

        // Empty state: a calm accent circle and one line, shown only while the camera is off.
        var emptyGlyph = Icon("\uE768", 24);
        emptyGlyph.HorizontalAlignment = HorizontalAlignment.Center;
        emptyGlyph.VerticalAlignment = VerticalAlignment.Center;
        var emptyCircle = new Border { Width = 64, Height = 64, CornerRadius = new CornerRadius(32),
            Background = Tint(40), HorizontalAlignment = HorizontalAlignment.Center, Child = emptyGlyph };
        var emptyLine = Muted("Start the camera to preview", 14);
        emptyLine.HorizontalAlignment = HorizontalAlignment.Center;
        var empty = Stack(emptyCircle, emptyLine);
        empty.Spacing = 12;
        empty.HorizontalAlignment = HorizontalAlignment.Center;
        empty.VerticalAlignment = VerticalAlignment.Center;
        surface.Children.Insert(0, empty);

        // Controls, in one floating pill. Labels are kept so the pill can shrink to icons on narrow windows.
        var pillLabels = new List<TextBlock>();
        Button PillButton(Button button, string glyph, string text, bool primary)
        {
            var label = Label(text, 13, true);
            pillLabels.Add(label);
            button.Content = Actions(Icon(glyph, 14), label);
            button.CornerRadius = new CornerRadius(18);
            button.Padding = new Thickness(14, 8, 14, 8);
            button.MinHeight = 36;
            button.BorderThickness = new Thickness(0);
            button.Background = primary ? Palette.InkBrush() : Palette.ClearBrush();
            button.Foreground = primary ? Palette.PaperBrush() : Palette.InkBrush();
            button.Tag = label;
            Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(button, text);
            ToolTipService.SetToolTip(button, text);
            return button;
        }
        PillButton(start, "\uE768", "Start camera", true);
        PillButton(stop, "\uE71A", "Stop", false);
        PillButton(photo, "\uE722", "Take photo", false);
        PillButton(test, "\uE77B", "Test face", false);
        var pill = Actions(start, stop, photo, test);
        pill.Spacing = 6;
        var pillShell = new Border { Child = pill, CornerRadius = new CornerRadius(24), Padding = new Thickness(8),
            Background = new SolidColorBrush(Windows.UI.Color.FromArgb(230, 255, 255, 255)),
            HorizontalAlignment = HorizontalAlignment.Center, VerticalAlignment = VerticalAlignment.Bottom,
            Margin = new Thickness(0, 0, 0, 16) };

        // Status chip (top left), camera chip (top right).
        var dot = new Border { Width = 8, Height = 8, CornerRadius = new CornerRadius(4), VerticalAlignment = VerticalAlignment.Center };
        message.Text = "Camera off";
        message.FontSize = 13;
        var statusChip = new Border { CornerRadius = new CornerRadius(14), Padding = new Thickness(12, 6, 12, 6),
            Background = new SolidColorBrush(Windows.UI.Color.FromArgb(230, 255, 255, 255)),
            HorizontalAlignment = HorizontalAlignment.Left, VerticalAlignment = VerticalAlignment.Top, Margin = new Thickness(14),
            Child = Actions(dot, message) };
        var cameraText = Label("Camera 0", 13, true);
        var cameraChip = new Button { CornerRadius = new CornerRadius(14), Padding = new Thickness(12, 6, 12, 6),
            BorderThickness = new Thickness(0), Background = new SolidColorBrush(Windows.UI.Color.FromArgb(230, 255, 255, 255)),
            Content = Actions(Icon("\uE714", 12), cameraText), HorizontalAlignment = HorizontalAlignment.Right,
            VerticalAlignment = VerticalAlignment.Top, Margin = new Thickness(14) };
        number.Width = 160;
        number.HorizontalAlignment = HorizontalAlignment.Left;
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(number, "Camera index");
        cameraChip.Flyout = new Flyout { Content = Stack(Label("Camera index", 13, true), number) };
        number.ValueChanged += (_, _) => cameraText.Text = $"Camera {(double.IsFinite(number.Value) ? (int)number.Value : 0)}";
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(cameraChip, "Choose camera");
        ToolTipService.SetToolTip(cameraChip, "Choose the camera");

        // State: the empty state, the chips and the buttons follow the camera.
        void State()
        {
            bool busy = stop.IsEnabled;  // Run enables Stop while the camera is on; the number box is off the page now.
            start.Visibility = busy ? Visibility.Collapsed : Visibility.Visible;
            stop.Visibility = busy ? Visibility.Visible : Visibility.Collapsed;
            photo.Visibility = busy ? Visibility.Visible : Visibility.Collapsed;
            photo.IsEnabled = busy;
            test.IsEnabled = !busy;
            cameraChip.IsEnabled = !busy;
            empty.Visibility = busy ? Visibility.Collapsed : Visibility.Visible;
            dot.Background = busy ? Palette.AccentBrush() : new SolidColorBrush(Windows.UI.Color.FromArgb(255, 170, 174, 178));
        }
        stop.IsEnabledChanged += (_, _) => State();
        State();

        // Overlays go above the picture.
        surface.Children.Add(statusChip);
        surface.Children.Add(cameraChip);
        surface.Children.Add(pillShell);

        // Narrow windows: the pill shows icons only, so it still fits.
        void Arrange(double width)
        {
            bool narrow = width < 520;
            foreach (var label in pillLabels) label.Visibility = narrow ? Visibility.Collapsed : Visibility.Visible;
            pill.Spacing = narrow ? 2 : 6;
        }
        surface.SizeChanged += (_, e) => Arrange(e.NewSize.Width);
        Arrange(960);

        // Quiet links below the stage.
        static void Quiet(Button button, string glyph, string text)
        {
            button.Content = Actions(Icon(glyph, 13), Label(text, 13));
            button.Background = Palette.ClearBrush();
            button.BorderThickness = new Thickness(0);
            button.Padding = new Thickness(0, 6, 12, 6);
            Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(button, text);
        }
        var photos = ButtonFor("Open folder", () =>
        {
            var folder = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.MyPictures), "Haze Unlock");
            Directory.CreateDirectory(folder);
            Process.Start(new ProcessStartInfo(folder) { UseShellExecute = true });
            return Task.CompletedTask;
        });
        Quiet(photos, "\uE8B7", "Open photos");
        ToolTipService.SetToolTip(photos, @"Pictures\Haze Unlock");
        var permissions = Link("Open permissions", "ms-settings:privacy-webcam");
        Quiet(permissions, "\uE72E", "Camera permissions");
        var links = Actions(photos, permissions);
        links.Spacing = 8;

        // One centred column, never wider than 1000 px.
        var column = new StackPanel { Spacing = 20, MaxWidth = 1000, HorizontalAlignment = HorizontalAlignment.Stretch };
        column.Children.Add(header);
        column.Children.Add(surface);
        column.Children.Add(links);
        body.Children.Add(column);
    }
}
