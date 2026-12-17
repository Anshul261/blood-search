$ErrorActionPreference = "Stop"
$source = Join-Path $PSScriptRoot "BloodSearchPreview.cs"
$directory = Join-Path $env:TEMP "BloodSearchWindowsPreview"
New-Item -ItemType Directory -Force -Path $directory | Out-Null
Copy-Item -LiteralPath $source -Destination (Join-Path $directory "BloodSearchPreview.cs") -Force
$framework = "C:\Windows\Microsoft.NET\Framework64\v4.0.30319"
$executable = Join-Path $directory "BloodSearch.Preview.exe"
$references = @(
    (Join-Path $framework "WPF\PresentationFramework.dll"),
    (Join-Path $framework "WPF\PresentationCore.dll"),
    (Join-Path $framework "WPF\WindowsBase.dll"),
    (Join-Path $framework "System.Xaml.dll")
)
$arguments = @("/nologo", "/codepage:65001", "/target:winexe", "/platform:x64", "/out:$executable")
foreach ($reference in $references) { $arguments += "/reference:$reference" }
$arguments += (Join-Path $directory "BloodSearchPreview.cs")
& (Join-Path $framework "csc.exe") @arguments
if ($LASTEXITCODE -ne 0) { throw "The Windows C# compiler failed." }
foreach ($mode in @("search", "commands", "dark")) {
    $image = Join-Path $directory "$mode.png"
    Remove-Item -LiteralPath $image, "$image.error.txt" -ErrorAction SilentlyContinue
    $launchArguments = "--capture `"$image`""
    if ($mode -eq "commands") { $launchArguments += " --commands" }
    if ($mode -eq "dark") { $launchArguments += " --dark" }
    $process = Start-Process -FilePath $executable -ArgumentList $launchArguments -PassThru
    if (-not $process.WaitForExit(15000)) {
        Stop-Process -Id $process.Id
        throw "Preview renderer timed out."
    }
    if ($process.ExitCode -ne 0 -or -not (Test-Path -LiteralPath $image)) {
        $errorFile = "$image.error.txt"
        if (Test-Path -LiteralPath $errorFile) { Get-Content -LiteralPath $errorFile }
        throw "Windows preview rendering failed: $mode"
    }
}
$output = Join-Path $PSScriptRoot "..\dist\windows-preview"
New-Item -ItemType Directory -Force -Path $output | Out-Null
foreach ($name in @("BloodSearch.Preview.exe", "search.png", "commands.png", "dark.png")) {
    Copy-Item -LiteralPath (Join-Path $directory $name) -Destination $output -Force
}
Get-ChildItem -LiteralPath $output | Select-Object Name,Length,FullName | ConvertTo-Json
