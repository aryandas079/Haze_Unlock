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
        static TextBlock Note(string text)
        {
            var note = Label(text, 13);
            note.Opacity = .68;
            return note;
        }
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

        surface.Background = new SolidColorBrush(Windows.UI.Color.FromArgb(255,28,30,34));
        surface.CornerRadius = new CornerRadius(8,8,0,0);
        void FitCamera()
        {
            if (surface.ActualWidth <= 0) return;
            var natural = Math.Round(surface.ActualWidth * 9 / 16);
            surface.Height = Math.Clamp(scroll.ActualHeight - 250, 240, Math.Max(240, natural));
        }
        resizePreview = FitCamera;
        surface.SizeChanged += (_,_) => FitCamera();
        var cameraIcon = Icon(glyphs[2],32);
        cameraIcon.Foreground = Palette.PaperBrush();
        cameraIcon.Opacity = .7;
        var idleTitle = Label("Camera is off",15);
        idleTitle.Foreground = Palette.PaperBrush();
        idleTitle.TextAlignment = TextAlignment.Center;
        var empty = Stack(cameraIcon,idleTitle);
        empty.Spacing = 14;
        empty.VerticalAlignment = VerticalAlignment.Center;
        surface.Children.Insert(0,Viewfinder(empty));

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
        message.Text = "Ready for preview";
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
        var toolbar = PreviewStrip(status,buttons);
        var preview = SectionFrame(Stack(surface,toolbar),0);
        preview.VerticalAlignment = VerticalAlignment.Top;

        number.Width = double.NaN;
        number.HorizontalAlignment = HorizontalAlignment.Stretch;
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(number,"Camera index");
        var source = Stack(Actions(ToolIcon("\uE714"),Label("Camera source",16,true)),
            Label("Camera index",14,true),number,Note("Use 0 for the default camera."));
        source.Spacing = 8;
        test.HorizontalAlignment = HorizontalAlignment.Stretch;
        var verify = Stack(Actions(ToolIcon("\uE77B"),Label("Face test",16,true)),
            Note("Check your saved profile without locking Windows."),test);
        verify.Spacing = 10;
        var side = Stack(source,new Border { Height = 1, Background = Hairline() },verify);
        side.Spacing = 14;
        var tools = SectionFrame(side,16);
        tools.VerticalAlignment = VerticalAlignment.Top;
        var stage = Columns(preview,tools,new GridLength(238));
        stage.SizeChanged += (_,e) => stage.ColumnDefinitions[1].Width =
            new GridLength(Math.Clamp(Math.Round(e.NewSize.Width * .28),236,420));
        body.Children.Add(stage);

        Button Shortcut(string glyph, string title, string note, Button button)
        {
            var text = Stack(Label(title,14,true),Note(note));
            text.Spacing = 2;
            var content = Columns(ToolIcon(glyph),text,new GridLength(1,GridUnitType.Star));
            content.ColumnDefinitions[0].Width = GridLength.Auto;
            content.ColumnSpacing = 12;
            button.Content = Columns(content,Icon("\uE8A7",13),GridLength.Auto);
            button.Background = Palette.ClearBrush();
            button.BorderThickness = new Thickness(1);
            button.BorderBrush = Hairline();
            button.HorizontalAlignment = button.HorizontalContentAlignment = HorizontalAlignment.Stretch;
            button.CornerRadius = new CornerRadius(6);
            button.Padding = new Thickness(14,12,14,12);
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

