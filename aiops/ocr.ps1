# Reads the text in a picture or a scanned PDF with the OCR that is part of Windows. Nothing is installed and nothing leaves this computer.
param([Parameter(Mandatory)][string]$Path, [int]$MaxPages = 5)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Data.Pdf.PdfDocument, Windows.Data.Pdf, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType = WindowsRuntime]
$null = [Windows.Storage.Streams.InMemoryRandomAccessStream, Windows.Storage.Streams, ContentType = WindowsRuntime]
$methods = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 }
$withResult = ($methods | Where-Object { $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
$noResult = ($methods | Where-Object { $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncAction' })[0]
function Wait-Result($job, [type]$type) { $t = $withResult.MakeGenericMethod($type).Invoke($null, @($job)); $null = $t.Wait(30000); $t.Result }
function Wait-Done($job) { $t = $noResult.Invoke($null, @($job)); $null = $t.Wait(30000) }

$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if (-not $engine) { $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage((New-Object Windows.Globalization.Language 'en-US')) }
if (-not $engine) { exit 3 }
$max = [Windows.Media.Ocr.OcrEngine]::MaxImageDimension

function Read-Picture($stream) {
  $decoder = Wait-Result ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
  $change = New-Object Windows.Graphics.Imaging.BitmapTransform
  $big = [Math]::Max($decoder.PixelWidth, $decoder.PixelHeight)
  $scale = if ($big -gt $max) { $max / $big } elseif ($big -lt 1400) { 1400 / $big } else { 1 }
  $change.ScaledWidth = [uint32]($decoder.PixelWidth * $scale); $change.ScaledHeight = [uint32]($decoder.PixelHeight * $scale)
  $change.InterpolationMode = [Windows.Graphics.Imaging.BitmapInterpolationMode]::Fant
  $picture = Wait-Result ($decoder.GetSoftwareBitmapAsync([Windows.Graphics.Imaging.BitmapPixelFormat]::Bgra8, [Windows.Graphics.Imaging.BitmapAlphaMode]::Premultiplied, $change, [Windows.Graphics.Imaging.ExifOrientationMode]::RespectExifOrientation, [Windows.Graphics.Imaging.ColorManagementMode]::DoNotColorManage)) ([Windows.Graphics.Imaging.SoftwareBitmap])
  $read = Wait-Result ($engine.RecognizeAsync($picture)) ([Windows.Media.Ocr.OcrResult])
  # words with their place, so the lines of a table can be put together again: left, top, width, height, word
  foreach ($line in $read.Lines) { foreach ($w in $line.Words) { $r = $w.BoundingRect; "{0}`t{1}`t{2}`t{3}`t{4}" -f [int]$r.X, [int]$r.Y, [int]$r.Width, [int]$r.Height, $w.Text } }
  '--page--'
}
$file = Wait-Result ([Windows.Storage.StorageFile]::GetFileFromPathAsync($Path)) ([Windows.Storage.StorageFile])
if ($Path -like '*.pdf') {
  $doc = Wait-Result ([Windows.Data.Pdf.PdfDocument]::LoadFromFileAsync($file)) ([Windows.Data.Pdf.PdfDocument])
  for ($n = 0; $n -lt [Math]::Min($doc.PageCount, $MaxPages); $n++) {
    $page = $doc.GetPage($n); $stream = New-Object Windows.Storage.Streams.InMemoryRandomAccessStream
    $look = New-Object Windows.Data.Pdf.PdfPageRenderOptions; $look.DestinationWidth = 1800
    Wait-Done ($page.RenderToStreamAsync($stream, $look)); Read-Picture $stream; $page.Dispose()
  }
} else { Read-Picture (Wait-Result ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])) }
