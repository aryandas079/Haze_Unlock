using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using static HazeUnlock.Project;

namespace HazeUnlock;

public sealed partial class MainWindow
{
    (Action<double,int> Progress, Action<bool> ShowCapture) BuildSetup(Grid surface, TextBlock message, Button start, Button stop)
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
        static Grid Setting(string glyph, string title, TextBlock detail, Button action)
        {
            detail.Opacity = .68;
            action.MinWidth = 110;
            var text = Stack(Label(title,15,true),detail);
            text.Spacing = 3;
            var row = Split(Actions(ToolIcon(glyph),text),action,GridLength.Auto);
            row.Margin = new Thickness(4,12,4,12);
            return row;
        }

        var stage = new Grid { Height = 254, CornerRadius = new CornerRadius(8,8,0,0),
            Background = new SolidColorBrush(Windows.UI.Color.FromArgb(255,28,30,34)) };
        surface.Background = new SolidColorBrush(Windows.UI.Color.FromArgb(255,41,44,49));
        var ring = new Border { Child = surface, BorderThickness = new Thickness(2),
            BorderBrush = new SolidColorBrush(Windows.UI.Color.FromArgb(160,255,255,255)),
            HorizontalAlignment = HorizontalAlignment.Center, VerticalAlignment = VerticalAlignment.Center };
        stage.Children.Add(Viewfinder(ring));
        message.Text = "Look straight at the camera.";
        message.FontSize = 14;
        message.TextAlignment = TextAlignment.Left;
        message.Margin = new Thickness(0);
        start.Content = Actions(Icon("\uE714"),Label("Start setup",14,true));
        var controls = Actions(stop);
        controls.HorizontalAlignment = HorizontalAlignment.Center;
        
        var preview = SectionFrame(Stack(stage,PreviewStrip(message,controls)),0);

        var percent = Label("0%",15,true);
        var bar = new ProgressBar { Maximum = 100, Height = 5, Foreground = Palette.AccentBrush(),
            Background = Palette.SurfaceBrush(), Margin = new Thickness(0,5,0,6) };
        var list = Stack(Split(WithInfo("Face capture", "Follow the seven prompts in even light. The profile is saved only after all seven steps.", 16),percent,GridLength.Auto),bar);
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

        var layout = Split(preview,SectionFrame(list,14),new GridLength(260));
        void FitSetup()
        {
            var width = layout.ActualWidth;
            if (width <= 0) return;
            var rail = Math.Clamp(Math.Round(width * .29),266,420);
            layout.ColumnDefinitions[1].Width = new GridLength(rail);
            stage.Height = Math.Clamp(scroll.ActualHeight - 188, 250, Math.Max(250, width - rail - 32));
            surface.Width = surface.Height = stage.Height - 40;
            ring.CornerRadius = surface.CornerRadius = new CornerRadius(stage.Height / 2);
            list.Spacing = Math.Clamp(Math.Round((stage.Height - 250) / 10) + 4,4,40);
        }
        resizePreview = FitSetup;
        layout.SizeChanged += (_,_) => FitSetup();
        layout.Visibility = Visibility.Collapsed;
        body.Children.Add(layout);
        if (!HasFace && !HasPin) guided = true;
        var title = Label("",23,true);
        var subtitle = Label("",14);
        subtitle.Opacity = .72;
        var testFace = ButtonFor("Test face", () => Navigate(2));
        testFace.Content = Actions(Icon("\uE714",16), Label("Open camera"));
        testFace.Background = Palette.PaperBrush();
        var buttons = Actions(start,testFace);
        buttons.Margin = new Thickness(0,14,0,0);
        var intro = Stack(title,subtitle,buttons);
        intro.VerticalAlignment = VerticalAlignment.Center;

        // A small, camera-off illustration replaces the empty viewfinder.
        var art = new Grid { Width = 166, Height = 166 };
        foreach (int size in new[] { 166, 132, 100 })
            art.Children.Add(new Border {
                Width = size, Height = size, CornerRadius = new CornerRadius(size/2),
                Background = size == 100 ? Palette.PaperBrush() : Tint(12),
                BorderThickness = new Thickness(1), BorderBrush = Tint(24)
            });
        var portrait = Icon("\uE77B",44);
        art.Children.Add(portrait);
        var check = Icon("\uE73E",15);
        check.Foreground = Palette.PaperBrush();
        var saved = new Border { Width = 32, Height = 32, CornerRadius = new CornerRadius(16),
            Background = Palette.InkBrush(), Child = check, Margin = new Thickness(74,74,0,0) };
        art.Children.Add(saved);
        var hero = new Border { Background = Tint(17), CornerRadius = new CornerRadius(14),
            Padding = new Thickness(30,22,30,22), Child = Split(intro,art,GridLength.Auto) };

        var pinNote = Label("",13);
        var providerNote = Label("",13);
        var savePin = ButtonFor("Save PIN", SavePin);
        var install = Installer(false);
        var settings = Stack(
            Setting("\uE72E","Windows PIN",pinNote,savePin),
            new Border { Height = 1, Background = Hairline() },
            Setting("\uE8D7","Windows sign-in",providerNote,install));
        settings.Spacing = 4;
        var card = SectionFrame(settings);
        card.Padding = new Thickness(18,6,18,6);
        card.Margin = new Thickness(0,16,0,0);
        var overview = Stack(hero,card);
        overview.Spacing = 0;
        overview.SizeChanged += (_,e) =>
        {
            art.Visibility = e.NewSize.Width < 575 ? Visibility.Collapsed : Visibility.Visible;
        };
        body.Children.Add(overview);

        void Emphasize(Button button, bool primary)
        {
            button.Background = primary ? Palette.InkBrush() : Palette.SurfaceBrush();
            button.Foreground = primary ? Palette.PaperBrush() : Palette.InkBrush();
        }
        updateGuide = () =>
        {
            bool enrolled = HasFace, pin = HasPin, registered = Registered();
            bool ready = enrolled && pin && registered;
            title.Text = enrolled ? "Face ID added" : "Add your face";
            subtitle.Text = !File.Exists(Python) ? "Prepare components to get started." :
                !enrolled ? "Follow seven short prompts using your camera." :
                !pin ? "Next, save your Windows PIN." :
                !registered ? "Install Windows sign-in to finish setup." : "Your face profile is saved on this PC.";
            saved.Visibility = enrolled ? Visibility.Visible : Visibility.Collapsed;
            start.Content = enrolled ? "Replace face" : "Start setup";
            start.IsEnabled = File.Exists(Python);
            testFace.Visibility = enrolled ? Visibility.Visible : Visibility.Collapsed;
            pinNote.Text = pin ? "Saved for Haze" : "Not saved";
            providerNote.Text = registered ? "Provider registered" : "Not registered";
            savePin.Content = pin ? "Update PIN" : "Save PIN";
            install.Content = registered ? "Reinstall" : "Install";
            savePin.IsEnabled = !guided || enrolled;
            install.IsEnabled = enrolled;
            Emphasize(start, !enrolled);
            Emphasize(testFace, ready);
            Emphasize(savePin, enrolled && !pin);
            Emphasize(install, enrolled && pin && !registered);
        };
        updateGuide();
        void ShowCapture(bool active)
        {
            // The camera selector lives on another page. Drive visibility from this session.
            if (tab != 1 || !body.Children.Contains(layout)) return;
            bool idle = !active;
            if (prepareButton != null) prepareButton.IsEnabled = idle;
            overview.Visibility = idle ? Visibility.Visible : Visibility.Collapsed;
            layout.Visibility = idle ? Visibility.Collapsed : Visibility.Visible;
            stop.Visibility = idle ? Visibility.Collapsed : Visibility.Visible;
            if (idle) updateGuide?.Invoke();
            else
            {
                var finish = surface.Children.OfType<Viewbox>().FirstOrDefault(v => v.Name == "FaceAdded");
                if (finish != null) surface.Children.Remove(finish);
                scroll.ChangeView(0, 0, null, true);
                FitSetup();
            }
        }

        int previous = -1;
        void Update(double value,int current)
        {
            if (bar.Value == value && previous == current) return;
            percent.Text = $"{(int)value}%";
            bar.Value = value;
            if (previous == current) return;
            previous = current;
            for (int i = 0; i < steps.Count; i++)
            {
                var (badge,index,caption) = steps[i];
                index.Text = i < current ? "✓" : (i+1).ToString();
                badge.BorderBrush = i > current ? Hairline() : Palette.ClearBrush();
                badge.BorderThickness = new Thickness(1);
                badge.Background = i == current ? Palette.InkBrush() : i < current ? Tint(46) : Palette.ClearBrush();
                index.Foreground = i == current ? Palette.PaperBrush() : Palette.InkBrush();
                caption.FontWeight = i == current ? Microsoft.UI.Text.FontWeights.SemiBold : Microsoft.UI.Text.FontWeights.Normal;
                caption.Opacity = i > current ? .68 : 1;
            }
        }
        Update(0,0);
        return (Update, ShowCapture);
    }
}
