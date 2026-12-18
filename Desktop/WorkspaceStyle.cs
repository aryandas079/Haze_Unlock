using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;

namespace HazeUnlock;

public sealed partial class MainWindow
{
    internal static Button Info(string title, string details, UIElement? extra = null)
    {
        var content = Stack(Label(title, 15, true), Label(details));
        content.MaxWidth = 300;
        content.Spacing = 8;
        if (extra != null) content.Children.Add(extra);
        var button = new Button {
            Content = Icon("\uE946", 16), Width = 28, Height = 28, MinWidth = 0, MinHeight = 0,
            Padding = new Thickness(0), Background = Palette.ClearBrush(), BorderThickness = new Thickness(0),
            CornerRadius = new CornerRadius(14), VerticalAlignment = VerticalAlignment.Center,
            Flyout = new Flyout { Content = content }
        };
        var name = "More about " + title;
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(button, name);
        ToolTipService.SetToolTip(button, name);
        return button;
    }

    static StackPanel WithInfo(string label, string details, int size = 14)
    {
        var row = Actions(Label(label, size, true), Info(label, details));
        row.Spacing = 4;
        return row;
    }

    static SolidColorBrush Hairline() => new(Windows.UI.Color.FromArgb(32, 18, 27, 33));

    static Border SectionFrame(UIElement child, int inset = 16) => new()
    {
        Child = child, Padding = new Thickness(inset), CornerRadius = new CornerRadius(9),
        BorderThickness = new Thickness(1), BorderBrush = Hairline(),
        Background = Palette.PaperBrush()
    };

    static Border ToolIcon(string glyph) => new()
    {
        Child = Icon(glyph, 17), Width = 34, Height = 34,
        Background = Tint(26), CornerRadius = new CornerRadius(7)
    };

    static Grid Viewfinder(UIElement content)
    {
        var grid = new Grid();
        grid.Children.Add(content);
        foreach (bool left in new[] { true, false })
        foreach (bool top in new[] { true, false })
            grid.Children.Add(new Border {
                Width = 22, Height = 22, Margin = new Thickness(18), Opacity = .55,
                HorizontalAlignment = left ? HorizontalAlignment.Left : HorizontalAlignment.Right,
                VerticalAlignment = top ? VerticalAlignment.Top : VerticalAlignment.Bottom,
                BorderBrush = Palette.PaperBrush(), IsHitTestVisible = false,
                BorderThickness = new Thickness(left ? 2 : 0, top ? 2 : 0, left ? 0 : 2, top ? 0 : 2)
            });
        return grid;
    }

    static Border PreviewStrip(FrameworkElement status, FrameworkElement buttons)
    {
        var layout = new Grid { ColumnSpacing = 12 };
        layout.ColumnDefinitions.Add(new ColumnDefinition());
        layout.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        Grid.SetColumn(buttons, 1);
        layout.Children.Add(status);
        layout.Children.Add(buttons);
        return new Border { Child = layout, Padding = new Thickness(14,12,14,12) };
    }
}
