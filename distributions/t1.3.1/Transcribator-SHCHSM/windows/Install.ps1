# Транскрибатор ШЧСМ - установщик (Windows PowerShell 5.1).
# Запускается как файл в рамках политики Windows.
$ErrorActionPreference = 'Stop'
try { [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false) } catch {}
Add-Type -AssemblyName System.IO.Compression.FileSystem

$PackageRoot = $PSScriptRoot
$Automated = ($env:SHCHSM_AUTOMATED -eq '1')

$FfmpegUrl = 'https://github.com/GyanD/codexffmpeg/releases/download/9.1/ffmpeg-9.1-essentials_build.zip'
$FfmpegSha256 = 'b9bbbb3acece000cbeec994f856649354e52c773807841e78908374b24d658fd'
$EngineUrl = 'https://github.com/ggml-org/whisper.cpp/releases/download/v1.8.2/whisper-bin-x64.zip'
$EngineSha256 = 'b1514ebc099765e39fa37eb780b92a140a94c86bb0b3b3d98226b38825979732'
$ModelUrl = 'https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-large-v3-turbo.bin'
$ModelSize = 1624555275

function Assert-Package {
  $base = Split-Path -Parent $PackageRoot
  $manifest = [IO.File]::ReadAllBytes((Join-Path $base 'FILES.sha256'))
  $signature = [IO.File]::ReadAllBytes((Join-Path $base 'FILES.sig'))
  $rsa = [Security.Cryptography.RSA]::Create()
  try {
    $rsa.FromXmlString('<RSAKeyValue><Modulus>p6aR822I5qbSTXTKQTOWWlAfl+tJJJUHrSpkAGwFZZ8Ys5NYh4vcST5tSw4FhzvFLZ/Bij1x0/N+jjUTXXZsam7L61c/zm2ucThviqwvA4v7zCJrr3OhsbO3fB0u0TT44j7RTDBVstsaBrC4CppLVYspzkECw/XSf0xlQwSUqIItbwtvZwwIjWsoUZVGnHS6d6/gTWJyCgNd1j0QtdvcKFXTbKoBIWGPphD/WriceiHfVAXKUodU6Qp6nZt65Y3ytZxcF0piy+MaXKuht/XYR60ETxEtqPX4LWjU6aN5YYLYkovUa/0JbDrHspgdGOylYJYhdFXvhlYNaALGvwc6UrxkoAwHlSOwnEJKsJDHY8DhyNG9wzUBcxyEXqyVc1tq4Nxb/+qoSIonditpOKgVtTXNiC8cHZAKzZjfThysoKb7ZHe7pOmgk8KR/LMeXlo2ty0KHNYcX9wQLPiedo8Dpinfs9QO5xqoxdvVO6gIFGpI97u7LOtw0Sxq0aybKOGh</Modulus><Exponent>AQAB</Exponent></RSAKeyValue>')
    if (-not $rsa.VerifyData($manifest, $signature, [Security.Cryptography.HashAlgorithmName]::SHA256, [Security.Cryptography.RSASignaturePadding]::Pkcs1)) { throw 'PACKAGE_SIGNATURE_INVALID' }
  } finally { $rsa.Dispose() }
  foreach ($line in ([Text.Encoding]::UTF8.GetString($manifest) -split "`n")) {
    if ($line.Length -eq 0) { continue }
    if ($line -cnotmatch '^([0-9a-f]{64})  (.+)$') { throw 'PACKAGE_MANIFEST_INVALID' }
    $expected = $Matches[1]; $relative = $Matches[2]
    $p = Join-Path $base $relative
    if ((Get-Item -LiteralPath $p -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'PACKAGE_LINK' }
    if ((Get-FileHash -LiteralPath $p -Algorithm SHA256).Hash -ne $expected) { throw 'PACKAGE_FILE_MISMATCH' }
  }
}
try { Assert-Package } catch { Write-Host ('Проверка пакета не пройдена. ' + $_.Exception.Message); exit 1 }

. (Join-Path $PackageRoot 'Integrity.ps1')
. (Join-Path $PackageRoot 'Ensure-Runtime.ps1')

function Confirm-Install {
  if ($Automated) { return ([Console]::ReadLine() -ceq 'INSTALL T1.3.1') }
  Add-Type -AssemblyName PresentationFramework
  $dialog = New-Object System.Windows.Window
  $dialog.Title = 'Транскрибатор ШЧСМ'
  $dialog.WindowStartupLocation = 'CenterScreen'
  $dialog.SizeToContent = 'WidthAndHeight'
  $dialog.ResizeMode = 'CanResize'
  $panel = New-Object System.Windows.Controls.StackPanel
  $panel.Width = 460
  $panel.Margin = '24'
  $dialog.Content = $panel
  $title = New-Object System.Windows.Controls.TextBlock
  $title.Text = 'Что нового в T1.3.1'
  $title.FontSize = 22
  [void]$panel.Children.Add($title)
  $body = New-Object System.Windows.Controls.TextBlock
  $body.TextWrapping = 'Wrap'
  $body.FontSize = 15
  $body.Margin = '0,16,0,20'
  $body.Text = @'
• До обновления можно увидеть список изменений.
• Проверяем конвертер, движок распознавания и модель.
• При обработке записи конвертер не открывает ссылки в интернете.

Установятся плеер и команда запуска. При необходимости загрузятся программы, библиотеки Microsoft и модель (около 2 ГБ). Ваш словарь, тексты и записи сохранятся.

Файлы проверены по подписи проекта. Система не подтверждала издателя. Если сомневаетесь в источнике, выберите «Позже».
'@
  [void]$panel.Children.Add($body)
  $buttons = New-Object System.Windows.Controls.StackPanel
  $buttons.Orientation = 'Horizontal'
  $buttons.HorizontalAlignment = 'Right'
  $cancel = New-Object System.Windows.Controls.Button
  $cancel.Content = 'Позже'
  $cancel.IsCancel = $true
  $cancel.IsDefault = $true
  $cancel.Add_Click({ $dialog.DialogResult = $false })
  $install = New-Object System.Windows.Controls.Button
  $install.Content = 'Установить'
  $install.Add_Click({ $dialog.DialogResult = $true })
  foreach ($control in @($cancel, $install)) {
    $control.Padding = '18,8'
    $control.Margin = '6,0'
    [void]$buttons.Children.Add($control)
  }
  [void]$panel.Children.Add($buttons)
  return ($dialog.ShowDialog() -eq $true)
}

function Get-TshRoot {
  if ($Automated -and -not [string]::IsNullOrWhiteSpace($env:SHCHSM_TEST_ROOT)) { return $env:SHCHSM_TEST_ROOT }
  return (Join-Path $env:USERPROFILE '.transcriber-shchsm')
}

function Expand-ZipEntry {
  param($Entry, [string]$Destination)
  $in = $Entry.Open()
  try {
    $out = [IO.File]::Create($Destination)
    try { $in.CopyTo($out) } finally { $out.Dispose() }
  } finally { $in.Dispose() }
}

function Install-Ffmpeg {
  param([string]$Root, [string]$BinDir)
  if (Test-Pins $BinDir $FfmpegPins) { Write-Host '[OK] ffmpeg проверен'; return }
  Write-Host '-> Скачиваю ffmpeg ~105 МБ, один раз, несколько минут...'
  $stage = Join-Path $Root ('stage_ffmpeg_' + [guid]::NewGuid().ToString('N'))
  [void][IO.Directory]::CreateDirectory($stage)
  try {
    $zipPath = Join-Path $stage 'ffmpeg.zip'
    Save-Download $FfmpegUrl $zipPath
    if ((Get-FileSha256 $zipPath) -ne $FfmpegSha256) { throw 'FFMPEG_SHA256_MISMATCH' }
    Write-Host '-> Распаковываю...'
    $zip = [IO.Compression.ZipFile]::OpenRead($zipPath)
    try {
      foreach ($name in @('ffmpeg.exe', 'ffprobe.exe')) {
        $entry = @($zip.Entries | Where-Object { $_.Name -ieq $name })
        if ($entry.Count -ne 1) { throw 'FFMPEG_MISSING_OR_AMBIGUOUS' }
        Expand-ZipEntry $entry[0] (Join-Path $stage $name)
      }
    } finally { $zip.Dispose() }
    if (-not (Test-Pins $stage $FfmpegPins)) { throw 'FFMPEG_FILES_MISMATCH' }
    foreach ($name in @('ffprobe.exe', 'ffmpeg.exe')) {
      $f = Join-Path $stage $name
      if (Test-Path -LiteralPath $f -PathType Leaf) { Copy-Item -LiteralPath $f -Destination (Join-Path $BinDir $name) -Force }
    }
  } finally { Remove-Item -LiteralPath $stage -Recurse -Force -ErrorAction SilentlyContinue }
  if (-not (Test-Path -LiteralPath (Join-Path $BinDir 'ffmpeg.exe') -PathType Leaf)) { throw 'ffmpeg.exe не найден после распаковки' }
  Write-Host '[OK] ffmpeg установлен'
}

function Install-Engine {
  param([string]$Root, [string]$BinDir)
  if (Test-Pins $BinDir $EnginePins) { Write-Host '[OK] Движок проверен'; return }
  Write-Host '-> Скачиваю движок whisper.cpp v1.8.2...'
  $stage = Join-Path $Root ('stage_engine_' + [guid]::NewGuid().ToString('N'))
  [void][IO.Directory]::CreateDirectory($stage)
  try {
    $zipPath = Join-Path $stage 'engine.zip'
    Save-Download $EngineUrl $zipPath
    # SHA-256 is checked BEFORE anything is extracted.
    if ((Get-FileSha256 $zipPath) -ne $EngineSha256) { throw 'ENGINE_SHA256_MISMATCH' }
    $unpacked = Join-Path $stage 'unpacked'
    [void][IO.Directory]::CreateDirectory($unpacked)
    $zip = [IO.Compression.ZipFile]::OpenRead($zipPath)
    try {
      $exes = @($zip.Entries | Where-Object { $_.Name -ieq 'whisper-cli.exe' })
      if ($exes.Count -ne 1) { throw 'ENGINE_EXE_MISSING_OR_AMBIGUOUS' }
      $prefix = $exes[0].FullName.Substring(0, $exes[0].FullName.Length - $exes[0].Name.Length)
      $dlls = @($zip.Entries | Where-Object {
        $_.Name -like '*.dll' -and $_.FullName.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase) -and
        $_.FullName.Substring($prefix.Length).IndexOf('/') -lt 0
      })
      if ($dlls.Count -eq 0) { throw 'ENGINE_DLL_MISSING' }
      # Only leaf names are used for destinations, so archive paths cannot escape the staging folder.
      foreach ($d in $dlls) { Expand-ZipEntry $d (Join-Path $unpacked $d.Name) }
      Expand-ZipEntry $exes[0] (Join-Path $unpacked 'whisper-cli.exe')
    } finally { $zip.Dispose() }
    if (-not (Test-Pins $unpacked $EnginePins)) { throw 'ENGINE_FILES_MISMATCH' }
    foreach ($name in $EnginePins.Keys) {
      if ($name -like '*.dll') { Copy-Item -LiteralPath (Join-Path $unpacked $name) -Destination $BinDir -Force }
    }
    Copy-Item -LiteralPath (Join-Path $unpacked 'whisper-cli.exe') -Destination $BinDir -Force
  } finally { Remove-Item -LiteralPath $stage -Recurse -Force -ErrorAction SilentlyContinue }
  Write-Host '[OK] Движок установлен'
}

function Test-ModelFile {
  param([string]$Path)
  if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { return $false }
  if ((Get-Item -LiteralPath $Path).Length -ne $ModelSize) { return $false }
  return ((Get-FileSha256 $Path) -eq $ModelSha256)
}

function Install-Model {
  param([string]$ModelsDir)
  $model = Join-Path $ModelsDir 'ggml-large-v3-turbo.bin'
  if (Test-ModelFile $model) { Write-Host '[OK] Модель уже скачана'; return }
  if (Test-Path -LiteralPath $model) { Write-Host '[!] Найденная модель неполная или повреждена - скачиваю заново.' }
  Write-Host '-> Скачиваю модель ~1,5 ГБ, один раз, несколько минут...'
  $part = Join-Path $ModelsDir ('model_' + [guid]::NewGuid().ToString('N') + '.part')
  try {
    Save-Download $ModelUrl $part
    $got = (Get-Item -LiteralPath $part).Length
    if ($got -ne $ModelSize) { throw "Модель скачалась не полностью ($got байт из $ModelSize)" }
    if ((Get-FileSha256 $part) -ne $ModelSha256) { throw 'MODEL_SHA256_MISMATCH' }
    # The previous file is replaced only now that the new one is fully validated.
    if (Test-Path -LiteralPath $model) { [IO.File]::Replace($part, $model, $null) } else { [IO.File]::Move($part, $model) }
  } finally { Remove-Item -LiteralPath $part -Force -ErrorAction SilentlyContinue }
  Write-Host '[OK] Модель скачана'
}

function Install-Main {
  if (-not (Confirm-Install)) { Write-Host 'Установка отменена. Файлы не изменены.'; exit 2 }
  $root = Get-TshRoot
  $bin = Join-Path $root 'bin'
  $models = Join-Path $root 'models'
  [void][IO.Directory]::CreateDirectory($bin)
  [void][IO.Directory]::CreateDirectory($models)

  Write-Host '=============================================='
  Write-Host '   Транскрибатор ШЧСМ - установка (Windows)'
  Write-Host '=============================================='
  Write-Host ''

  Install-Ffmpeg $root $bin
  Install-Engine $root $bin
  Assert-LocalTools $bin
  Ensure-Runtime $root $bin
  Write-Host '[OK] Движок запускается'
  Install-Model $models

  # Glossary: failing silently would distort the names.
  $glossary = Join-Path (Split-Path -Parent $PackageRoot) 'glossary.txt'
  if (-not (Test-Path -LiteralPath $glossary -PathType Leaf)) { $glossary = Join-Path $PackageRoot 'glossary.txt' }
  if (-not (Test-Path -LiteralPath $glossary -PathType Leaf)) {
    throw 'Не найден словарь имён (glossary.txt). Распакуйте архив целиком и запустите установщик из папки "windows".'
  }
  if (-not (Test-Path -LiteralPath (Join-Path $root 'glossary.txt'))) {
    [IO.File]::Copy($glossary, (Join-Path $root 'glossary.txt'), $false)
  }
  $viewer = Join-Path (Split-Path -Parent $PackageRoot) 'Player.html'
  Copy-Item -LiteralPath $viewer -Destination (Join-Path $root 'Player.html') -Force
  Write-Host '[OK] Словарь установлен'

  foreach ($name in @('Transcribe.ps1', 'Integrity.ps1')) {
    $src = Join-Path $PackageRoot $name
    if (-not (Test-Path -LiteralPath $src -PathType Leaf)) { throw "Не найден файл пакета: $name" }
    Copy-Item -LiteralPath $src -Destination (Join-Path $root $name) -Force
  }
  if (-not (Test-Path -LiteralPath (Join-Path $root 'Transcribe.ps1') -PathType Leaf)) { throw 'Transcribe.ps1 не установлен' }
  Write-Host '[OK] Скрипты установлены'

  # Desktop (native known folder: follows OneDrive redirection).
  $desktop = [Environment]::GetFolderPath('Desktop')
  if ([string]::IsNullOrWhiteSpace($desktop)) { $desktop = Join-Path $env:USERPROFILE 'Desktop' }
  $base = Join-Path $desktop 'Транскрибатор ШЧСМ'
  [void][IO.Directory]::CreateDirectory((Join-Path $base 'Положите аудио сюда'))
  [void][IO.Directory]::CreateDirectory((Join-Path $base 'Готовые тексты'))
  $launcherSrc = Join-Path $PackageRoot '2-Transcribe.bat'
  if (-not (Test-Path -LiteralPath $launcherSrc -PathType Leaf)) { throw 'Не найден 2-Transcribe.bat' }
  $launcher = Join-Path $base 'ТРАНСКРИБИРОВАТЬ.bat'
  Copy-Item -LiteralPath $launcherSrc -Destination $launcher -Force
  if (-not (Test-Path -LiteralPath $launcher -PathType Leaf)) { throw 'Не удалось создать кнопку "ТРАНСКРИБИРОВАТЬ" на Рабочем столе.' }
  Write-Host '[OK] Папка "Транскрибатор ШЧСМ" создана на Рабочем столе'

  Write-Host ''
  Write-Host '=============================================='
  Write-Host ' ГОТОВО. Как пользоваться (три шага):'
  Write-Host ''
  Write-Host '   На Рабочем столе появилась папка "Транскрибатор ШЧСМ".'
  Write-Host '   Внутри неё:'
  Write-Host '     1. "Положите аудио сюда"  - киньте туда лекцию или голосовое'
  Write-Host '     2. "ТРАНСКРИБИРОВАТЬ"     - дважды щёлкните по нему'
  Write-Host '     3. "Готовые тексты"       - заберите готовый текст'
  Write-Host ''
  Write-Host '   Имя текста = имя вашего аудио + пометка "(транскрипция)".'
  Write-Host '   Например:  Лекция 5 июля.mp3  ->  Лекция 5 июля (транскрипция).txt'
  Write-Host '=============================================='
  if (-not $Automated) { Start-Process -FilePath 'explorer.exe' -ArgumentList (ConvertTo-WinArg $base) }
}

try {
  Install-Main
} catch {
  Write-Host ('[!] ' + $_.Exception.Message)
  Write-Host '    Установка остановлена. Если проверка не пройдена, не запускайте файлы и не отключайте защиту Windows.'
  exit 1
}
exit 0
