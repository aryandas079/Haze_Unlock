# Render the Windows icon family from one 512-unit drawing.
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing
$base = Join-Path $PSScriptRoot 'Assets\HazeUnlock'
$sizes = 16,20,24,32,40,48,64,96,128,256
$frames = [Collections.Generic.List[byte[]]]::new()
foreach ($size in ($sizes + 512)) {
    $canvas = [Drawing.Bitmap]::new(2048,2048)
    $g = [Drawing.Graphics]::FromImage($canvas)
    $g.ScaleTransform(4,4)
    $g.SmoothingMode = 'AntiAlias'
    $tile = [Drawing.Drawing2D.GraphicsPath]::new()
    $tile.AddArc(0,0,208,208,180,90)
    $tile.AddArc(304,0,208,208,270,90)
    $tile.AddArc(304,304,208,208,0,90)
    $tile.AddArc(0,304,208,208,90,90)
    $tile.CloseFigure()
    $g.FillPath([Drawing.Brushes]::Black,$tile)
    $tile.Dispose()
    $pen = [Drawing.Pen]::new([Drawing.Color]::White,[Math]::Max(28.0,580.0/$size))
    $pen.StartCap = $pen.EndCap = 'Round'
    $g.TranslateTransform(256,256)
    foreach ($turn in 1..4) {
        $g.DrawLine($pen,-168,-88,-168,-120)
        $g.DrawArc($pen,-168,-168,96,96,180,90)
        $g.DrawLine($pen,-120,-168,-88,-168)
        $g.RotateTransform(90)
    }
    $g.DrawLine($pen,-80,-64,-80,-32)
    $g.DrawLine($pen,80,-64,80,-32)
    $g.DrawLine($pen,4,-68,4,0)
    $g.DrawArc($pen,-44,-24,48,48,0,90)
    $g.DrawBezier($pen,-76,68,-40,112,40,112,76,68)
    $pen.Dispose()
    $g.Dispose()
    $bitmap = [Drawing.Bitmap]::new($size,$size)
    $g = [Drawing.Graphics]::FromImage($bitmap)
    $g.InterpolationMode = 'HighQualityBicubic'
    $g.PixelOffsetMode = 'HighQuality'
    $g.DrawImage($canvas,0,0,$size,$size)
    $g.Dispose()
    $canvas.Dispose()
    $buffer = [IO.MemoryStream]::new()
    $bitmap.Save($buffer,[Drawing.Imaging.ImageFormat]::Png)
    $frames.Add($buffer.ToArray())
    $buffer.Dispose()
    $bitmap.Dispose()
}
[IO.File]::WriteAllBytes("$base.png",$frames[$sizes.Count])
$writer = [IO.BinaryWriter]::new([IO.File]::Create("$base.ico"))
try {
    $writer.Write([int16]0)
    $writer.Write([int16]1)
    $writer.Write([int16]$sizes.Count)
    $offset = 6 + 16 * $sizes.Count
    for ($i=0; $i -lt $sizes.Count; $i++) {
        $writer.Write([byte]($sizes[$i] % 256))
        $writer.Write([byte]($sizes[$i] % 256))
        $writer.Write([int16]0)
        $writer.Write([int16]1)
        $writer.Write([int16]32)
        $writer.Write($frames[$i].Length)
        $writer.Write($offset)
        $offset += $frames[$i].Length
    }
    for ($i=0; $i -lt $sizes.Count; $i++) { $writer.Write($frames[$i]) }
} finally { $writer.Dispose() }
