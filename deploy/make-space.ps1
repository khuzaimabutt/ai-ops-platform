# Builds a clean folder you can push to a Hugging Face Space. Usage:  .\deploy\make-space.ps1 -Out D:\ai-ops-space
param([string]$Out = "D:\ai-ops-space")
$root = Split-Path -Parent $PSScriptRoot
if (Test-Path $Out) { Remove-Item $Out -Recurse -Force }
New-Item -ItemType Directory -Force $Out | Out-Null
foreach ($d in "aiops", "web", "reports") { Copy-Item "$root\$d" "$Out\$d" -Recurse }
New-Item -ItemType Directory -Force "$Out\data" | Out-Null
Copy-Item "$root\data\*" "$Out\data" -Recurse -Exclude "models", "accounts.json", "secret.key", "*.txt"
Copy-Item "$root\requirements.txt" $Out
Copy-Item "$root\deploy\huggingface\Dockerfile" $Out
Copy-Item "$root\deploy\huggingface\README.md" $Out
Get-ChildItem $Out -Recurse -Directory -Filter __pycache__ | Remove-Item -Recurse -Force
"Built $Out : " + (Get-ChildItem $Out -Recurse -File | Measure-Object).Count + " files, " + [math]::Round((Get-ChildItem $Out -Recurse -File | Measure-Object Length -Sum).Sum / 1MB, 1) + " MB"
