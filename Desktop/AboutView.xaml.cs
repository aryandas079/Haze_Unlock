using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Windows.System;

namespace HazeUnlock;

public sealed partial class AboutView : UserControl
{
    public AboutView()
    {
        InitializeComponent();
        Mark.Source = new Microsoft.UI.Xaml.Media.Imaging.BitmapImage(new Uri(Path.Combine(AppContext.BaseDirectory, "Assets", "HazeUnlock.png")));
        static Microsoft.UI.Xaml.Media.Imaging.BitmapImage Brand(string name) =>
            new(new Uri(Path.Combine(AppContext.BaseDirectory, "Assets", name + ".png")));
        LinkedInMark.Source = Brand("LinkedIn");
        GitHubMark.Source = Brand("GitHub");
        StoreMark.Source = Brand("Store");
        var c = Palette.Accent;
        Halo.Fill = new Microsoft.UI.Xaml.Media.SolidColorBrush(Windows.UI.Color.FromArgb(100,c.R,c.G,c.B));
        AboutVersionText.Text = $"Version {typeof(App).Assembly.GetName().Version?.ToString(3)}";
    }

    void LayoutChanged(object sender, SizeChangedEventArgs e)
    {
        bool stack = e.NewSize.Width < 600;
        Groups.ColumnSpacing = stack ? 0 : 16;
        Groups.ColumnDefinitions[1].Width = stack ? new GridLength(0) : new GridLength(1, GridUnitType.Star);
        Grid.SetColumn(Help, stack ? 0 : 1);
        Grid.SetRow(Help, stack ? 1 : 0);
        Help.Margin = new Thickness(0, stack ? 16 : 0, 0, 0);
        Artwork.Visibility = stack ? Visibility.Collapsed : Visibility.Visible;
    }

    Task<ContentDialogResult> Show(string title, string text) => new ContentDialog {
        XamlRoot = XamlRoot, Title = title, Content = text, CloseButtonText = "Close"
    }.ShowAsync().AsTask();

    async Task Open(string uri)
    {
        try { if (await Launcher.LaunchUriAsync(new Uri(uri))) return; }
        catch (Exception ex) { await Show("Unable to open link", ex.Message); return; }
        await Show("Unable to open link", uri);
    }

    async void OpenExternalUrl_Click(object sender, RoutedEventArgs e) => await Open((string)((Button)sender).Tag);
    async void ExploreOtherApps_Click(object sender, RoutedEventArgs e) => await Open("ms-windows-store://publisher/?name=aryandas");

    async void Privacy_Click(object sender, RoutedEventArgs e) => await Show("Privacy and security",
        "The camera engine processes frames locally. Windows DPAPI protects your face profile and sign-in credential on this PC. A standard RGB camera can mistake a photo or recording for a live face. Keep your Windows PIN available.");

    async void Info_Click(object sender, RoutedEventArgs e)
    {
        var choice = await new ContentDialog { XamlRoot = XamlRoot, Title = "Haze Unlock",
            Content = "Face sign-in and walk-away locking for Windows.", PrimaryButtonText = "Read guide",
            SecondaryButtonText = "Apache 2.0 license", CloseButtonText = "Close" }.ShowAsync();
        if (choice != ContentDialogResult.None)
            await Read(Project.FileAt(choice == ContentDialogResult.Primary ? "README.md" : "LICENSE"));
    }

    async void OpenLogs_Click(object sender, RoutedEventArgs e) => await Read(@"C:\Users\Public\HazeUnlock.log");

    async Task Read(string path)
    {
        if (!File.Exists(path)) { await Show("File unavailable", path); return; }
        try { System.Diagnostics.Process.Start("notepad.exe", new[] { path }); }
        catch (Exception ex) { await Show("Unable to open file", ex.Message); }
    }
}



