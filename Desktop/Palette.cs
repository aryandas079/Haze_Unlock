using System.Globalization;
using System.Text.Json.Nodes;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI;
using Windows.UI;
using static HazeUnlock.Project;

namespace HazeUnlock;

// The whole app uses three colours: black, white and one accent that the user picks in Settings.
internal static class Palette
{
    public static readonly Color Ink = Color.FromArgb(255, 0, 0, 0);
    public static readonly Color Paper = Color.FromArgb(255, 255, 255, 255);
    public static readonly Color DefaultAccent = Color.FromArgb(255, 0x2F, 0x6B, 0x4E);
    public static Color Accent { get; private set; } = DefaultAccent;

    static string ThemeFile => FileAt(@"data\theme.json");

    public static SolidColorBrush InkBrush() => new(Ink);
    public static SolidColorBrush PaperBrush() => new(Paper);
    public static SolidColorBrush AccentBrush() => new(Accent);
    // A faint black tint for card and button surfaces, so they read as shapes without outlines.
    public static SolidColorBrush SurfaceBrush() => new(Color.FromArgb(16, 0, 0, 0));
    public static SolidColorBrush ClearBrush() => new(Colors.Transparent);

    public static void Load()
    {
        Accent = DefaultAccent;
        try
        {
            if (File.Exists(ThemeFile) && JsonNode.Parse(File.ReadAllText(ThemeFile))?["accent"]?.ToString() is string hex
                && TryParse(hex, out var color))
                Accent = color;
        }
        catch (Exception) { Accent = DefaultAccent; }
    }

    public static void Save(Color color)
    {
        Directory.CreateDirectory(FileAt("data"));
        var data = new JsonObject { ["accent"] = $"#{color.R:X2}{color.G:X2}{color.B:X2}" };
        var temp = ThemeFile + Guid.NewGuid().ToString("N");
        try
        {
            File.WriteAllText(temp, data.ToJsonString());
            File.Move(temp, ThemeFile, true);
        }
        finally { File.Delete(temp); }
        Accent = color;
    }

    static bool TryParse(string hex, out Color color)
    {
        color = DefaultAccent;
        hex = hex.Trim().TrimStart('#');
        if (hex.Length != 6 || !int.TryParse(hex, NumberStyles.HexNumber, CultureInfo.InvariantCulture, out int value))
            return false;
        color = Color.FromArgb(255, (byte)(value >> 16), (byte)(value >> 8), (byte)value);
        return true;
    }
}
