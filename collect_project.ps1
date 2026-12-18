
$ErrorActionPreference = "Stop"

$Root = Get-Location
$Output = Join-Path $Root "original_project.txt"

$ExcludeDirs = @(
    ".git",
    ".dart_tool",
    "build",
    ".venv",
    "venv",
    "__pycache__",
    "node_modules",
    ".idea",
    ".pytest_cache"
)

$ExcludeFiles = @(
    "*.g.dart",
    "*.freezed.dart",
    ".flutter-plugins",
    ".flutter-plugins-dependencies",
    "project_bundle.txt",
    "original_project.txt",
    "collect_project.ps1"
)

$Extensions = @(
    ".py", ".dart", ".sql", ".yaml", ".yml",
    ".json", ".toml", ".md", ".txt",
    ".env.example", ".ps1", ".xml",
    ".gradle", ".properties"
)

"PROJECT ROOT: $Root" | Set-Content $Output -Encoding UTF8

$Files = Get-ChildItem $Root -Recurse -File | Where-Object {
    $file = $_
    $relative = $file.FullName.Substring($Root.Path.Length)

    $excludedDir = $false
    foreach ($dir in $ExcludeDirs) {
        if ($relative -match "[\\/]$([regex]::Escape($dir))[\\/]") {
            $excludedDir = $true
            break
        }
    }

    $excludedFile = $false
    foreach ($pattern in $ExcludeFiles) {
        if ($file.Name -like $pattern) {
            $excludedFile = $true
            break
        }
    }

    -not $excludedDir -and
    -not $excludedFile -and
    ($Extensions -contains $file.Extension -or $file.Name -eq ".env.example")
}

foreach ($file in $Files) {
    Add-Content $Output "`n`n===== FILE: $($file.FullName) =====" -Encoding UTF8

    try {
        Get-Content $file.FullName -Raw -ErrorAction Stop |
            Add-Content $Output -Encoding UTF8
    }
    catch {
        Add-Content $Output "[READ ERROR: $($_.Exception.Message)]"
    }
}

Write-Host "Done: $Output"
Write-Host "Files collected: $($Files.Count)"
Write-Host "Output size: $((Get-Item $Output).Length) bytes"

 # .\collect_project.ps1 (how it works)