using System.Diagnostics;
using System.Text.Json.Nodes;
using System.Threading.Channels;

namespace HazeUnlock;

public sealed partial class MainWindow
{
    static async IAsyncEnumerable<JsonObject> CameraFrames(Process process)
    {
        // At most one pending preview. The last line (completion or error) is always delivered.
        var frames = Channel.CreateBounded<string>(new BoundedChannelOptions(1) {
            FullMode = BoundedChannelFullMode.DropOldest, SingleWriter = true, SingleReader = true
        });
        using var cancel = new CancellationTokenSource();
        var token = cancel.Token;
        var pump = Task.Run(async () =>
        {
            try
            {
                while (await process.StandardOutput.ReadLineAsync(token) is string line)
                    frames.Writer.TryWrite(line);
                frames.Writer.TryComplete();
            }
            catch (Exception ex) { frames.Writer.TryComplete(ex); }
        });
        try
        {
            while (await frames.Reader.WaitToReadAsync().AsTask().WaitAsync(TimeSpan.FromSeconds(20)))
            {
                if (frames.Reader.TryRead(out var line))
                    yield return JsonNode.Parse(line)!.AsObject();
            }
        }
        finally
        {
            cancel.Cancel();
            await pump;
        }
    }
}
