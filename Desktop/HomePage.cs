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
        verdict = Label("Checking face sign-in",20,true);
        verdictNote = Label("Checking this PC…");
        verdictNote.Opacity = .74;
        readiness = Label("Face sign-in",13);
        readiness.Opacity = .7;
        nextAction = ButtonFor("Face setup", () => Navigate(nextPage), true);
        nextAction.VerticalAlignment = VerticalAlignment.Center;
        var summary = new Grid { ColumnSpacing = 18, Padding = new Thickness(0,4,0,4),
            BorderThickness = new Thickness(0), BorderBrush = Palette.SurfaceBrush() };
        summary.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        summary.ColumnDefinitions.Add(new ColumnDefinition());
        summary.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        summary.Children.Add(Logo(56));
        var info = Stack(verdict,verdictNote);
        Grid.SetColumn(info,1);
        summary.Children.Add(info);
        Grid.SetColumn(nextAction,2);
        summary.Children.Add(nextAction);
        body.Children.Add(summary);

        static Grid Heading(string title)
        {
            var header = new Grid { Height = 34, Margin = new Thickness(0,0,0,6) };
            header.Children.Add(title == "Sign-in status"
                ? WithInfo(title, "These checks cover your profile, saved credential, service and provider. Windows checks the PIN only at sign-in.", 17)
                : Label(title,17,true));
            return header;
        }
        var heading = Heading("Sign-in status");
        var refresh = ButtonFor("Refresh",Refresh);
        refresh.HorizontalAlignment = HorizontalAlignment.Right;
        refresh.Content = Actions(Icon("\uE72C",14),Label("Refresh",13));
        refresh.Padding = new Thickness(8,4,8,4);
        refresh.Background = Palette.ClearBrush();
        heading.Children.Add(refresh);
        var rows = new StackPanel();
        void Check(string glyph, string title, TextBlock value)
        {
            var row = new Grid { Padding = new Thickness(0,11,0,11), ColumnSpacing = 12 };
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

        rows.Children.Add(readiness);
        readiness.Margin = new Thickness(0,12,0,0);
        var shortcuts = new StackPanel { Spacing = 4 };
        shortcuts.Children.Add(Heading("Shortcuts"));
        void Shortcut(int page,string title,string detail)
        {
            var button = ButtonFor(title, () => Navigate(page));
            var content = new Grid { ColumnSpacing = 10 };
            content.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            content.ColumnDefinitions.Add(new ColumnDefinition());
            content.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            content.Children.Add(ToolIcon(glyphs[page]));
            var text = Label(title,14,true);
            ToolTipService.SetToolTip(button,detail);
            Grid.SetColumn(text,1);
            content.Children.Add(text);
            var arrow = Icon("\uE76C",12);
            Grid.SetColumn(arrow,2);
            content.Children.Add(arrow);
            button.Content = content;
            button.Padding = new Thickness(6,13,6,13);
            button.Background = Palette.ClearBrush();
            button.HorizontalAlignment = button.HorizontalContentAlignment = HorizontalAlignment.Stretch;
            Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(button,title);
            if (shortcuts.Children.Count > 1) shortcuts.Children.Add(new Border { Height = 1, Background = Palette.SurfaceBrush() });
            shortcuts.Children.Add(button);
        }
        Shortcut(2,"Open camera","Preview and test your face");
        Shortcut(1,"Face setup","Manage your profile and PIN");
        Shortcut(3,"Settings","Lock delay and unlock sound");
        var panels = new Grid { Margin = new Thickness(0,20,0,0), ColumnSpacing = 18 };
        panels.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1.24,GridUnitType.Star) });
        panels.ColumnDefinitions.Add(new ColumnDefinition());
        var statusPanel = Stack(heading,rows);
        statusPanel.Spacing = 0;
        panels.Children.Add(SectionFrame(statusPanel));
        var quick = SectionFrame(shortcuts);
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
            System.Text.Json.Nodes.JsonObject? reply = null;
            string result;
            try
            {
                reply = await SendCommand("STATUS", 900);
                result = reply?["status"]?.ToString() switch
                {
                    "ready" => "Running", "unconfigured" => "Needs enrollment", _ => "Offline"
                };
            }
            catch (UnauthorizedAccessException) { result = "Access denied"; }
            if (tab != 0 || current != daemon) return;
            daemon.Text = result;
            if (guard.Text == "Offline" && reply?["guard"]?.ToString() == "true") guard.Text = "Running";
            bool ready = profile.Text == "Saved" && credentials.Text == "Saved"
                && provider.Text == "Registered" && daemon.Text == "Running";
            int count = new[] { profile, credentials, provider, daemon }.Count(item => item.Text is "Saved" or "Registered" or "Running");
            readiness.Text = $"{count} of 4 sign-in checks passed";
            nextPage = ready ? 2 : 1;
            nextAction.Content = nextPage switch { 2 => "Open camera", 1 => "Continue setup", _ => "Open settings" };
            verdict.Text = ready ? "Setup checks passed" : "Face sign-in needs setup";
            verdictNote.Text = ready ? "Your profile and sign-in service are ready." :
                profile.Text != "Saved" ? "Start by creating a face profile on this PC." :
                credentials.Text != "Saved" ? "Save your sign-in credential in Setup." :
                daemon.Text == "Needs enrollment" ? "Complete face enrollment in Setup." :
                provider.Text != "Registered" ? "Install Windows sign-in from Setup." : "Use Install in Setup to repair the face service.";
            foreach (var (value, dot) in checks)
                dot.Background = new SolidColorBrush(value.Text switch {
                    "Saved" or "Running" or "Registered" => Windows.UI.Color.FromArgb(255,28,132,91),
                    "Disabled" => Colors.Gray,
                    _ => Windows.UI.Color.FromArgb(255,200,117,12)
                });
        }
        catch (Exception ex) { Notify(ex.Message, true); }
        finally
        {
            updating = false;
            if (tab == 0 && daemon.Text == "Checking…" && !notice.IsOpen) _ = Refresh();
        }
    }


}
