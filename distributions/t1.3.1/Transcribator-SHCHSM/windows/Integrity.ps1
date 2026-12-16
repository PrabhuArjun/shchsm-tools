# SHA-256 of files extracted from the fixed, independently checked upstream archives.
$FfmpegPins = @{
  'ffmpeg.exe'  = 'ed8f66cb877087a96f5bbb40a2944f0e764f2ad8870d5cb647360d912e62bc07'
  'ffprobe.exe' = 'df0199f606faa88e9ad192732a7c3987acfb647663534c297772e17730611a08'
}
$EnginePins = @{
  'whisper-cli.exe' = 'dc1648751878e91acb5cfaa69bd85cff64ede44497a108844ad9d4f106cb14e8'
  'whisper.dll' = '4155edb6868810b56423cb0089fee85f4e8739fb86053b269f4e7c6350ec61ff'
  'ggml-base.dll' = '3eefa9a256a7ef4774ec07d553ccecb771498a92000d0db7ab3443d79b795e86'
  'ggml-cpu.dll' = '91240f9a352783312430e3b5d816621675afd2dfb9df28161bea235c4b7f1ce3'
  'ggml.dll' = '4f681cca3014879e623b9b44f69b0864a9ddd530c32ce05c106105f4eec0897a'
  'SDL2.dll' = 'de23db1694a3c7a4a735e7ecd3d214b2023cc2267922c6c35d30c7fc7370d677'
}
$ModelSha256 = '1fc70f774d38eb169993ac391eea357ef47c88757ef72ee5943879b7e8e2bc69'
function Get-FileSha256 {
  param([string]$Path)
  $sha = [Security.Cryptography.SHA256]::Create()
  $stream = [IO.File]::OpenRead($Path)
  try { return [BitConverter]::ToString($sha.ComputeHash($stream)).Replace('-', '').ToLowerInvariant() }
  finally { $stream.Dispose(); $sha.Dispose() }
}
function Test-Pins {
  param([string]$Folder, [hashtable]$Pins)
  foreach ($name in $Pins.Keys) {
    $path = Join-Path $Folder $name
    if (-not [IO.File]::Exists($path) -or (Get-FileSha256 $path) -ne $Pins[$name]) { return $false }
  }
  return $true
}
function Assert-LocalTools {
  param([string]$Folder)
  if (-not (Test-Pins $Folder $FfmpegPins) -or -not (Test-Pins $Folder $EnginePins)) {
    throw 'TOOL_SHA256_MISMATCH'
  }
  foreach ($file in Get-ChildItem -LiteralPath $Folder -File -Force -Filter '*.dll') {
    if (-not $EnginePins.ContainsKey($file.Name)) { throw 'UNEXPECTED_LIBRARY' }
  }
}
