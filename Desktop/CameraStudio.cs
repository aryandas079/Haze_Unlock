using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using System.Diagnostics;

namespace HazeUnlock;

public sealed partial class MainWindow
{
    void BuildCameraStudio(Grid surface, TextBlock message, NumberBox number, Button start,
        Button stop, Button photo, Button test)
    {
        static Border Card(UIElement child, int padding = 16) => new()
        {
            Background = Palette.PaperBrush(), CornerRadius = new CornerRadius(16),
            Padding = new Thickness(padding), Child = child
        };
        static TextBlock Note(string text)
        {
            var note = Label(text, 13);
            note.Opacity = .68;
            return note;
        }
        static Border Badge(string glyph) => new()
        {
            Width = 36, Height = 36, CornerRadius = new CornerRadius(11),
            Background = Tint(36), Child = Icon(glyph, 18)
        };
        static Grid Columns(UIElement left, FrameworkElement right, GridLength width)
        {
            var grid = new Grid { ColumnSpacing = 16 };
            grid.ColumnDefinitions.Add(new ColumnDefinition());
            grid.ColumnDefinitions.Add(new ColumnDefinition { Width = width });
            grid.Children.Add(left);
            Grid.SetColumn(right, 1);
            grid.Children.Add(right);
            return grid;
        }
        static void ActionLabel(Button button, string glyph, string title)
        {
            button.Content = Actions(Icon(glyph,15), Label(title,14,true));
            Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(button,title);
        }

        surface.Background = new SolidColorBrush(Windows.UI.Color.FromArgb(255,18,35,33));
        surface.CornerRadius = new CornerRadius(14);
        surface.SizeChanged += (_, e) =>
        {
            if (e.NewSize.Width > 0) surface.Height = Math.Round(e.NewSize.Width * 9 / 16);
        };
        var cameraIcon = Icon(glyphs[2],32);
        cameraIcon.Foreground = Palette.PaperBrush();
        var halo = new Border { Width = 84, Height = 84, CornerRadius = new CornerRadius(42),
            Background = Tint(100), BorderBrush = new SolidColorBrush(Windows.UI.Color.FromArgb(52,255,255,255)),
            BorderThickness = new Thickness(1), Child = cameraIcon };
        var idleTitle = Label("Camera is off",18,true);
        idleTitle.Foreground = Palette.PaperBrush();
        idleTitle.TextAlignment = TextAlignment.Center;
        var empty = Stack(halo,idleTitle);
        empty.Spacing = 14;
        empty.VerticalAlignment = VerticalAlignment.Center;
        surface.Children.Insert(0,empty);

        ActionLabel(start,"\uE714","Start camera");
        ActionLabel(stop,"\uE71A","Stop");
        ActionLabel(photo,"\uE722","Take photo");
        ActionLabel(test,"\uE77B","Test face");
        var dot = new Border { Width = 8, Height = 8, CornerRadius = new CornerRadius(4) };
        void State()
        {
            bool busy = !number.IsEnabled;
            start.Visibility = busy ? Visibility.Collapsed : Visibility.Visible;
            stop.Visibility = busy ? Visibility.Visible : Visibility.Collapsed;
            photo.Visibility = busy ? Visibility.Visible : Visibility.Collapsed;
            empty.Visibility = busy ? Visibility.Collapsed : Visibility.Visible;
            dot.Background = new SolidColorBrush(busy ? Microsoft.UI.Colors.SeaGreen : Microsoft.UI.Colors.Gray);
        }
        number.IsEnabledChanged += (_,_) => State();
        State();
        message.Text = "Start the camera to preview and take photos.";
        message.TextAlignment = TextAlignment.Left;
        message.FontSize = 13;
        var status = new Grid { ColumnSpacing = 9 };
        status.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        status.ColumnDefinitions.Add(new ColumnDefinition());
        status.Children.Add(dot);
        Grid.SetColumn(message,1);
        status.Children.Add(message);
        var buttons = Actions(start,photo,stop);
        buttons.HorizontalAlignment = HorizontalAlignment.Center;
        var toolbar = Stack(status,buttons);
        toolbar.Spacing = 12;
        toolbar.Margin = new Thickness(6,6,6,4);
        var preview = Card(Stack(surface,toolbar),10);

        number.Width = double.NaN;
        number.HorizontalAlignment = HorizontalAlignment.Stretch;
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(number,"Camera index");
        var source = Stack(Actions(Badge("\uE714"),Label("Camera source",16,true)),
            Label("Camera index",14,true),number,Note("Use 0 for the default camera."));
        source.Spacing = 10;
        test.HorizontalAlignment = HorizontalAlignment.Stretch;
        var verify = Stack(Actions(Badge("\uE77B"),Label("Face test",16,true)),
            Note("Check your face against the saved profile without locking Windows."),test);
        verify.Spacing = 14;
        var side = Stack(Card(source),Card(verify));
        side.Spacing = 14;
        var stage = Columns(preview,side,new GridLength(238));
        stage.SizeChanged += (_,e) => stage.ColumnDefinitions[1].Width =
            new GridLength(Math.Clamp(Math.Round(e.NewSize.Width * .32),222,296));
        body.Children.Add(stage);

        Button Shortcut(string glyph, string title, string note, Button button)
        {
            var text = Stack(Label(title,14,true),Note(note));
            text.Spacing = 2;
            var content = Columns(Badge(glyph),text,new GridLength(1,GridUnitType.Star));
            content.ColumnDefinitions[0].Width = GridLength.Auto;
            content.ColumnSpacing = 12;
            button.Content = Columns(content,Icon("\uE8A7",13),GridLength.Auto);
            button.Background = Palette.PaperBrush();
            button.HorizontalAlignment = button.HorizontalContentAlignment = HorizontalAlignment.Stretch;
            button.CornerRadius = new CornerRadius(14);
            button.Padding = new Thickness(16,14,16,14);
            Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(button,title);
            return button;
        }
        var photos = Shortcut("\uE8B7","Open photos",@"Pictures\Haze Unlock",ButtonFor("Open folder", () =>
        {
            var folder = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.MyPictures), "Haze Unlock");
            Directory.CreateDirectory(folder);
            Process.Start(new ProcessStartInfo(folder) { UseShellExecute = true });
            return Task.CompletedTask;
        }));
        var permissions = Shortcut("\uE72E","Camera permissions","Manage access in Windows",
            Link("Open permissions","ms-settings:privacy-webcam"));
        var links = Columns(photos,permissions,new GridLength(1,GridUnitType.Star));
        links.Margin = new Thickness(0,14,0,0);
        body.Children.Add(links);
    }
}

