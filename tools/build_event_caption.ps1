# Compile the Chinese UI label on Windows. The CN client also uses an
# English REWARDS caption, so the displayed string is supplied by the plugin.
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing
$target = Join-Path $PSScriptRoot '..\arklocalizer\event_reward.png'
$bitmap = [System.Drawing.Bitmap]::new(218, 42)
$canvas = [System.Drawing.Graphics]::FromImage($bitmap)
$style = [System.Drawing.FontStyle]::Bold
$font = [System.Drawing.Font]::new("Microsoft YaHei", 36, $style, [System.Drawing.GraphicsUnit]::Pixel)
$brush = [System.Drawing.SolidBrush]::new([System.Drawing.Color]::FromArgb(191, 255, 255, 255))
$format = [System.Drawing.StringFormat]::GenericTypographic
try {
    $canvas.TextRenderingHint = [System.Drawing.Text.TextRenderingHint]::AntiAliasGridFit
    $format.Alignment = [System.Drawing.StringAlignment]::Center
    $format.LineAlignment = [System.Drawing.StringAlignment]::Center
    $canvas.DrawString("奖励", $font, $brush, [System.Drawing.PointF]::new(109, 20), $format)
    $bitmap.Save($target, [System.Drawing.Imaging.ImageFormat]::Png)
} finally {
    $format.Dispose()
    $brush.Dispose()
    $font.Dispose()
    $canvas.Dispose()
    $bitmap.Dispose()
}
