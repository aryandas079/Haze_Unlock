using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Shapes;
using System.Diagnostics;
using Windows.Foundation;

namespace HazeUnlock;

public sealed partial class MainWindow
{
    // Draw in a fixed coordinate space so the animation stays sharp at any window size.
    static async Task PlayFaceFinish(Grid surface, Func<bool> active, TextBlock message)
    {
        var canvas = new Canvas { Width = 200, Height = 200 };
        var view = new Viewbox { Child = canvas, IsHitTestVisible = false, Name = "FaceAdded" };
        surface.Children.Add(view);
        var white = Palette.PaperBrush();
        var mint = new SolidColorBrush(Windows.UI.Color.FromArgb(255, 121, 235, 183));
        Line Stroke(Brush brush, double thickness)
        {
            var line = new Line { Stroke = brush, StrokeThickness = thickness,
                StrokeStartLineCap = PenLineCap.Round, StrokeEndLineCap = PenLineCap.Round };
            canvas.Children.Add(line);
            return line;
        }
        var left = Stroke(white, 9);
        var right = Stroke(white, 9);
        var smile = new Polyline { Stroke = white, StrokeThickness = 7, StrokeLineJoin = PenLineJoin.Round,
            StrokeStartLineCap = PenLineCap.Round, StrokeEndLineCap = PenLineCap.Round };
        canvas.Children.Add(smile);
        var shortArm = Stroke(mint, 10);
        var longArm = Stroke(mint, 10);
        static void Segment(Line line, double x, double y, double u, double v)
        {
            line.X1 = x;
            line.Y1 = y;
            line.X2 = u;
            line.Y2 = v;
        }
        static double Ease(double t)
        {
            t = Math.Clamp(t, 0, 1);
            return t * t * (3 - 2 * t);
        }
        void Draw(double ms)
        {
            var appear = Ease(ms / 200);
            var fade = Ease((ms - 900) / 170);
            var wink = Ease((ms - 380) / 115) - Ease((ms - 605) / 145);
            var lift = 7 * (1 - appear);
            left.Opacity = right.Opacity = smile.Opacity = appear * (1 - fade);
            Segment(left, 73, 70 + lift, 73, 84 + lift);
            Segment(right, 127 - 8*wink, 70 + 8*wink + lift, 127 + 8*wink, 84 - 6*wink + lift);
            var mouth = new PointCollection();
            for (int i = -16; i <= 16; i++)
            {
                double x = i / 16d;
                mouth.Add(new Point(100 + 42*x, 114 + lift + (1-x*x) * (8 + 17*appear) - 4*wink*x));
            }
            smile.Points = mouth;
            double a = Math.Clamp((ms - 1040) / 115, 0, 1);
            double b = 1 - Math.Pow(1 - Math.Clamp((ms - 1155) / 270, 0, 1), 2);
            shortArm.Opacity = a > 0 ? 1 : 0;
            longArm.Opacity = b > 0 ? 1 : 0;
            Segment(shortArm, 56, 101, 56 + 30*a, 101 + 30*a);
            Segment(longArm, 86, 131, 86 + 60*b, 131 - 65*b);
            if (b == 1) message.Text = "Face ID added";
        }

        bool complete = false;
        try
        {
            var motion = new Windows.UI.ViewManagement.UISettings().AnimationsEnabled;
            var clock = Stopwatch.StartNew();
            while (motion && active() && clock.ElapsedMilliseconds < 1425)
            {
                Draw(clock.Elapsed.TotalMilliseconds);
                await Task.Delay(16);
            }
            if (!active()) return;
            Draw(1425);
            await Task.Delay(850);
            complete = active();
        }
        finally { if (!complete) surface.Children.Remove(view); }
    }
}
