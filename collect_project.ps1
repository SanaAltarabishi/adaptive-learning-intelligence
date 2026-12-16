
$ProjectRoot = Get-Location
$OutputFile = Join-Path $ProjectRoot "project_bundle.txt"

# مجلدات وملفات لا نريد قراءتها
$ExcludedDirs = @(
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    ".dart_tool",
    "build",
    ".idea",
    ".vscode",
    "node_modules",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache"
)

$ExcludedFiles = @(
    ".env",
    ".env.local",
    ".env.production",
    ".env.development",
    "project_bundle.txt",
    "collect_project.ps1"
)

$ExcludedExtensions = @(
    ".pyc",
    ".pyo",
    ".exe",
    ".dll",
    ".so",
    ".bin",
    ".db",
    ".sqlite",
    ".sqlite3",
    ".pdf",
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".zip",
    ".7z",
    ".rar",
    ".mp4",
    ".mp3",
    ".lock"
)

# ملفات نصية إضافية نريد استثناءها إذا احتوت أسرار
$SensitivePatterns = @(
    "*.pem",
    "*.key",
    "*.p12",
    "*.pfx",
    "*secret*",
    "*credentials*"
)

$Files = Get-ChildItem -Path $ProjectRoot -Recurse -File |
    Where-Object {
        $RelativePath = $_.FullName.Substring($ProjectRoot.Path.Length).TrimStart('\')

        $Parts = $RelativePath -split '[\\/]'

        $HasExcludedDir = @($Parts | Where-Object {
            $ExcludedDirs -contains $_
        }).Count -gt 0

        $ExcludedFiles -notcontains $_.Name -and
        $ExcludedExtensions -notcontains $_.Extension.ToLower() -and
        -not $HasExcludedDir -and
        -not ($SensitivePatterns | Where-Object {
            $_ -like $_.Name
        })
    }

$Writer = [System.IO.StreamWriter]::new(
    $OutputFile,
    $false,
    [System.Text.UTF8Encoding]::new($true)
)

try {
    foreach ($File in $Files) {
        $RelativePath = $File.FullName.Substring(
            $ProjectRoot.Path.Length
        ).TrimStart('\')

        $Writer.WriteLine("")
        $Writer.WriteLine("=" * 100)
        $Writer.WriteLine("FILE: $RelativePath")
        $Writer.WriteLine("=" * 100)

        try {
            $Content = Get-Content -LiteralPath $File.FullName -Raw -ErrorAction Stop
            $Writer.WriteLine($Content)
        }
        catch {
            $Writer.WriteLine("[Could not read this file]")
        }
    }
}
finally {
    $Writer.Close()
}

Write-Host "Project bundle created successfully!"
Write-Host "Output: $OutputFile"
Write-Host "Files included: $($Files.Count)"
Write-Host "Size: $([math]::Round((Get-Item $OutputFile).Length / 1MB, 2)) MB"
 # .\collect_project.ps1 (how it works)