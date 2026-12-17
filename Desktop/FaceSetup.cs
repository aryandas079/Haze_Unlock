using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;

namespace HazeUnlock;

public sealed partial class MainWindow
{
    Action<double,int> BuildSetup(Grid surface, TextBlock message, NumberBox number, Button start, Button stop)
    {
        static Grid Split(FrameworkElement left, FrameworkElement right, GridLength width)
        {
            var grid = new Grid { ColumnSpacing = 14 };
            grid.ColumnDefinitions.Add(new ColumnDefinition());
            grid.ColumnDefinitions.Add(new ColumnDefinition { Width = width });
            Grid.SetColumn(right,1);
            grid.Children.Add(left);
            grid.Children.Add(right);
            return grid;
        }
        static Border Card(UIElement child, int padding) => new() {
            Child = child, Background = Palette.PaperBrush(), Padding = new Thickness(padding),
            CornerRadius = new CornerRadius(16)
        };
        static FrameworkElement Connect(string glyph, string title, Button action)
        {
            var badge = new Border { Width = 32, Height = 32, Background = Tint(36),
                CornerRadius = new CornerRadius(10), Child = Icon(glyph) };
            return Card(Split(Actions(badge,Label(title,14,true)),action,GridLength.Auto),14);
        }

        var stage = new Grid { Height = 254, CornerRadius = new CornerRadius(13),
            Background = new SolidColorBrush(Windows.UI.Color.FromArgb(255,18,35,33)) };
        var face = Icon("\uE77B",64);
        face.Foreground = Palette.PaperBrush();
        face.Opacity = .85;
        surface.Children.Insert(0,face);
        surface.Background = Tint(96);
        var ring = new Border { Child = surface, BorderThickness = new Thickness(2),
            BorderBrush = new SolidColorBrush(Windows.UI.Color.FromArgb(180,217,244,230)),
            HorizontalAlignment = HorizontalAlignment.Center, VerticalAlignment = VerticalAlignment.Center };
        stage.Children.Add(ring);
        message.Text = "Centre your face in the circle to begin.";
        message.FontSize = 15;
        message.FontWeight = Microsoft.UI.Text.FontWeights.SemiBold;
        message.Margin = new Thickness(6,6,6,4);
        start.Content = Actions(Icon("\uE714"),Label("Start setup",14,true));
        var controls = Actions(start,stop);
        controls.HorizontalAlignment = HorizontalAlignment.Center;
        controls.Margin = new Thickness(0,0,0,4);
        void State()
        {
            bool idle = number.IsEnabled;
            face.Visibility = start.Visibility = idle ? Visibility.Visible : Visibility.Collapsed;
            stop.Visibility = idle ? Visibility.Collapsed : Visibility.Visible;
        }
        number.IsEnabledChanged += (_,_) => State();
        State();
        var preview = Card(Stack(stage,message,controls),10);

        var percent = Label("0%",15,true);
        var bar = new ProgressBar { Maximum = 100, Height = 5, Foreground = Palette.AccentBrush(),
            Background = Palette.SurfaceBrush(), Margin = new Thickness(0,5,0,6) };
        var list = Stack(Split(Label("Capture progress",17,true),percent,GridLength.Auto),bar);
        string[] prompts = ["Look straight ahead","Turn slightly left","Turn slightly right","Tilt your head up",
            "Tilt your head down","Smile naturally","Relax your expression"];
        var steps = new List<(Border Badge, TextBlock Index, TextBlock Caption)>();
        foreach (var prompt in prompts)
        {
            var index = Label("",12,true);
            index.TextAlignment = TextAlignment.Center;
            var badge = new Border { Child = index, Width = 24, Height = 24, CornerRadius = new CornerRadius(12) };
            var caption = Label(prompt);
            steps.Add((badge,index,caption));
            list.Children.Add(Actions(badge,caption));
        }
        list.Children.Add(new Border { Height = 1, Background = Palette.SurfaceBrush(), Margin = new Thickness(0,7,0,6) });
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(number,"Camera index");
        ToolTipService.SetToolTip(number,"Use 0 for the default camera.");
        list.Children.Add(Split(Label("Camera index",14,true),number,GridLength.Auto));
        var layout = Split(preview,Card(list,16),new GridLength(260));
        layout.SizeChanged += (_,e) =>
        {
            var width = e.NewSize.Width;
            layout.ColumnDefinitions[1].Width = new GridLength(Math.Clamp(Math.Round(width * .36),258,340));
            stage.Height = Math.Clamp(Math.Round(width * .36),250,350);
            surface.Width = surface.Height = stage.Height - 40;
            ring.CornerRadius = surface.CornerRadius = new CornerRadius(stage.Height / 2);
            list.Spacing = Math.Clamp(Math.Round((stage.Height - 250) / 10) + 6,6,16);
        };
        body.Children.Add(layout);
        var links = Split(Connect("\uE72E","Windows PIN",Tool("Open PIN setup","save_pin.py")),
            Connect("\uE8D7","Windows sign-in",Installer(false)),new GridLength(1,GridUnitType.Star));
        links.Margin = new Thickness(0,14,0,0);
        body.Children.Add(links);

        int previous = -1;
        void Update(double value,int current)
        {
            percent.Text = $"{(int)value}%";
            bar.Value = value;
            if (previous == current) return;
            previous = current;
            for (int i = 0; i < steps.Count; i++)
            {
                var (badge,index,caption) = steps[i];
                index.Text = i < current ? "✓" : (i+1).ToString();
                badge.Background = i == current ? Palette.InkBrush() : i < current ? Tint(64) : Palette.SurfaceBrush();
                index.Foreground = i == current ? Palette.PaperBrush() : Palette.InkBrush();
                caption.FontWeight = i == current ? Microsoft.UI.Text.FontWeights.SemiBold : Microsoft.UI.Text.FontWeights.Normal;
                caption.Opacity = i > current ? .68 : 1;
            }
        }
        Update(0,0);
        return Update;
    }
}
