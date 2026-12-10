$ErrorActionPreference = "Stop"

$ollamaExe = "$env:LOCALAPPDATA\Programs\Ollama\ollama.exe"
if (-not (Test-Path $ollamaExe)) {
    throw "Ollama executable not found at $ollamaExe"
}

$modelfile = Join-Path $PSScriptRoot "..\backend\Modelfile.deepseek-r1-qwen3-8b"
if (-not (Test-Path $modelfile)) {
    throw "Modelfile not found at $modelfile"
}

$snapshotsDir = Join-Path $HOME ".cache\huggingface\hub\models--unsloth--DeepSeek-R1-0528-Qwen3-8B-GGUF\snapshots"
$gguf = Get-ChildItem -LiteralPath $snapshotsDir -Filter "DeepSeek-R1-0528-Qwen3-8B-Q4_K_M.gguf" -File -Recurse -ErrorAction SilentlyContinue |
    Sort-Object LastWriteTime -Descending |
    Select-Object -First 1
if (-not $gguf) {
    throw "Cached DeepSeek GGUF not found under $snapshotsDir"
}

# Start Ollama server in background if not already listening on 11434
$listening = $false
try {
    $null = Invoke-RestMethod -Uri "http://localhost:11434/api/tags" -TimeoutSec 2
    $listening = $true
} catch {
    $listening = $false
}

if (-not $listening) {
    Write-Host "Starting Ollama server..."
    Start-Process -FilePath $ollamaExe -ArgumentList "serve" -WindowStyle Hidden
    Start-Sleep -Seconds 3
}

Write-Host "Registering local DeepSeek-R1-0528-Qwen3-8B GGUF as 'deepseek-r1-qwen3-8b'..."
$localModelfile = Join-Path $env:TEMP "cam-guard-modelfile-$([guid]::NewGuid().ToString('N'))"
try {
    $modelDefinition = (Get-Content -LiteralPath $modelfile -Raw).Replace("<LOCAL_GGUF_PATH>", $gguf.FullName)
    Set-Content -LiteralPath $localModelfile -Value $modelDefinition -NoNewline
    & $ollamaExe create deepseek-r1-qwen3-8b -f $localModelfile
    if ($LASTEXITCODE -ne 0) {
        throw "Ollama model registration failed with exit code $LASTEXITCODE"
    }
    & $ollamaExe list
} finally {
    if (Test-Path -LiteralPath $localModelfile) {
        Remove-Item -LiteralPath $localModelfile
    }
}
