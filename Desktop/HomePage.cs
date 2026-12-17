using Microsoft.UI;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using static HazeUnlock.Project;

namespace HazeUnlock;

public sealed partial class MainWindow
{
    Button nextAction = null!;
    TextBlock readiness = null!;
    int nextPage = 1;

    void Dashboard()
    {
        daemon = Label("Checking…"); guard = Label("Checking…"); provider = Label("Checking…");
        profile = Label("Checking…"); credentials = Label("Checking…");
        checks.Clear();
        nextPage = 1;
        verdict = Label("Checking face sign-in",24,true);
        verdictNote = Label("Checking this PC…");
        verdictNote.Opacity = .84;
        readiness = Label("Face sign-in",12,true);
        verdict.Foreground = verdictNote.Foreground = readiness.Foreground = Palette.PaperBrush();
        var tag = new Border { Background = new SolidColorBrush(Windows.UI.Color.FromArgb(36,255,255,255)),
            CornerRadius = new CornerRadius(14), HorizontalAlignment = HorizontalAlignment.Left,
            Padding = new Thickness(10,4,10,4), Child = readiness };
        nextAction = ButtonFor("Face setup", () => Navigate(nextPage));
        nextAction.Background = Palette.PaperBrush();
        nextAction.Margin = new Thickness(0,8,0,0);
        var intro = Stack(tag,verdict,verdictNote,nextAction);
        intro.VerticalAlignment = VerticalAlignment.Center;
        var hero = new Grid { Background = new SolidColorBrush(Windows.UI.Color.FromArgb(255,18,35,33)),
            CornerRadius = new CornerRadius(18), Padding = new Thickness(24,16,24,16) };
        hero.ColumnDefinitions.Add(new ColumnDefinition());
        hero.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        var art = new Grid { Width = 174, Height = 148 };
        foreach (int d in new[] { 148,114 })
            art.Children.Add(new Border { Width = d, Height = d, CornerRadius = new CornerRadius(d / 2),
                Background = Tint(76), BorderThickness = new Thickness(1),
                BorderBrush = new SolidColorBrush(Windows.UI.Color.FromArgb(48,255,255,255)) });
        art.Children.Add(Logo(76));
        Grid.SetColumn(art,1);
        hero.Children.Add(art);
        hero.Children.Add(intro);
        body.Children.Add(hero);

        static Grid Heading(string title)
        {
            var header = new Grid { Height = 34, Margin = new Thickness(0,0,0,6) };
            header.Children.Add(Label(title,17,true));
            return header;
        }
        var heading = Heading("System checks");
        var refresh = ButtonFor("Refresh",Refresh);
        refresh.HorizontalAlignment = HorizontalAlignment.Right;
        refresh.Content = Actions(Icon("\uE72C",14),Label("Refresh",13));
        refresh.Padding = new Thickness(8,4,8,4);
        refresh.Background = Palette.ClearBrush();
        heading.Children.Add(refresh);
        var rows = new StackPanel();
        void Check(string glyph, string title, TextBlock value)
        {
            var row = new Grid { Padding = new Thickness(0,9,0,9), ColumnSpacing = 12 };
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            row.ColumnDefinitions.Add(new ColumnDefinition());
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            row.Children.Add(Icon(glyph));
            var name = Label(title,14);
            Grid.SetColumn(name,1);
            row.Children.Add(name);
            var dot = new Border { Width = 8, Height = 8, CornerRadius = new CornerRadius(4) };
            checks.Add((value,dot));
            var status = Actions(dot,value);
            value.FontSize = 13;
            Grid.SetColumn(status,2);
            row.Children.Add(status);
            if (rows.Children.Count > 0) rows.Children.Add(new Border { Height = 1, Background = Palette.SurfaceBrush(), Margin = new Thickness(0) });
            rows.Children.Add(row);
        }
        Check(glyphs[1],"Face profile",profile);
        Check("\uE72E","Sign-in credential",credentials);
        Check("\uE9D9","Face service",daemon);
        Check("\uE8D7","Credential provider",provider);
        Check("\uE7BA","Walk-away guard",guard);

        var shortcuts = new StackPanel { Spacing = 4 };
        shortcuts.Children.Add(Heading("Quick actions"));
        void Shortcut(int page,string title,string detail)
        {
            var button = ButtonFor(title, () => Navigate(page));
            var content = new Grid { ColumnSpacing = 10 };
            content.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            content.ColumnDefinitions.Add(new ColumnDefinition());
            content.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            content.Children.Add(new Border { Child = Icon(glyphs[page],17), Width = 36, Height = 36,
                CornerRadius = new CornerRadius(11), Background = Tint(36) });
            var note = Label(detail,13);
            note.Opacity = .7;
            var text = Stack(Label(title,14,true),note);
            text.Spacing = 2;
            Grid.SetColumn(text,1);
            content.Children.Add(text);
            var arrow = Icon("\uE76C",12);
            Grid.SetColumn(arrow,2);
            content.Children.Add(arrow);
            button.Content = content;
            button.Padding = new Thickness(0,8,0,8);
            button.Background = Palette.ClearBrush();
            button.HorizontalAlignment = button.HorizontalContentAlignment = HorizontalAlignment.Stretch;
            Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(button,title);
            shortcuts.Children.Add(button);
        }
        Shortcut(2,"Open camera","Preview and test your face");
        Shortcut(1,"Face setup","Manage your profile and PIN");
        Shortcut(3,"Settings","Lock delay and unlock sound");
        static Border Card(UIElement content) => new() { Child = content, Background = Palette.PaperBrush(),
            CornerRadius = new CornerRadius(16), Padding = new Thickness(16,12,16,12) };
        var panels = new Grid { Margin = new Thickness(0,16,0,0), ColumnSpacing = 16 };
        panels.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1.24,GridUnitType.Star) });
        panels.ColumnDefinitions.Add(new ColumnDefinition());
        var statusPanel = Stack(heading,rows);
        statusPanel.Spacing = 0;
        panels.Children.Add(Card(statusPanel));
        var quick = Card(shortcuts);
        Grid.SetColumn(quick,1);
        panels.Children.Add(quick);
        body.Children.Add(panels);
    }
    async Task Refresh()
    {
        if (updating || tab != 0) return;
        updating = true;
        try
        {
            profile.Text = File.Exists(FileAt(@"data\face_profile.enc")) ? "Saved" : "Set up required";
            credentials.Text = File.Exists(FileAt(@"data\credentials.enc")) ? "Saved" : "Set up required";
            provider.Text = Registered() ? "Registered" : "Unregistered";
            var config = Settings();
            guard.Text = config.ContainsKey("timeout_seconds") && config["timeout_seconds"] == null
                ? "Disabled" : GuardRunning() ? "Running" : "Offline";
            var current = daemon;
            var result = await Status();
            if (tab != 0 || current != daemon) return;
            daemon.Text = result;
            bool ready = profile.Text == "Saved" && credentials.Text == "Saved"
                && provider.Text == "Registered" && daemon.Text == "Running";
            int count = new[] { profile, credentials, provider, daemon }.Count(item => item.Text is "Saved" or "Registered" or "Running");
            readiness.Text = $"{count} of 4 sign-in checks passed";
            nextPage = ready ? 2 : profile.Text != "Saved" || credentials.Text != "Saved" || daemon.Text == "Needs enrollment" ? 1 : 3;
            nextAction.Content = nextPage switch { 2 => "Open camera", 1 => "Continue setup", _ => "Open settings" };
            verdict.Text = ready ? "Face sign-in is ready" : "Finish setting up face sign-in";
            verdictNote.Text = ready ? "Your profile and sign-in service are ready." :
                profile.Text != "Saved" ? "Start by creating a face profile on this PC." :
                credentials.Text != "Saved" ? "Save your sign-in credential in Setup." :
                daemon.Text == "Needs enrollment" ? "Complete face enrollment in Setup." :
                provider.Text != "Registered" ? "Register the credential provider in Settings." : "Check the face service in Settings.";
            foreach (var (value, dot) in checks)
                dot.Background = new SolidColorBrush(value.Text switch {
                    "Saved" or "Running" or "Registered" => Windows.UI.Color.FromArgb(255,28,132,91),
                    "Disabled" => Colors.Gray,
                    _ => Windows.UI.Color.FromArgb(255,200,117,12)
                });
        }
        catch (Exception ex) { Notify(ex.Message, true); }
        finally { updating = false; }
    }


}
