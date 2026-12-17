# Native Windows UI preview

This is a **UI-only WPF prototype with sample data**. It is not the production
file-search application and does not index a Windows drive.

It demonstrates the floating launcher, Segoe UI typography, light/dark appearances,
keyboard navigation and a slash-command list. Name/path queries filter an in-memory
set of example filenames. File opening, refresh, folder selection and scheduling
are not connected to the real engines.

The prototype was compiled and rendered on a Windows host through WSL interop.
The images are WPF renders from a compiled Windows executable, not HTML mockups.
The recording/export mode renders only the prototype's own visual tree.

## Build on Windows

The build script uses the Windows .NET Framework C# compiler and WPF assemblies:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\windows-preview\build.ps1
```

It expects the 64-bit .NET Framework installation at
`C:\Windows\Microsoft.NET\Framework64\v4.0.30319`.
It builds in the Windows temporary directory, then copies the executable and
three preview images to `dist/windows-preview`.

From WSL, use the Windows host's PowerShell:

```sh
powershell.exe -NoProfile -ExecutionPolicy Bypass \
  -File "$(wslpath -w "$PWD/windows-preview/build.ps1")"
```

The `ExecutionPolicy` option applies to that PowerShell process. The script does
not change the machine's saved policy.

## Run

```powershell
.\dist\windows-preview\BloodSearch.Preview.exe
.\dist\windows-preview\BloodSearch.Preview.exe --dark
.\dist\windows-preview\BloodSearch.Preview.exe --commands
```

For a PNG render:

```powershell
.\dist\windows-preview\BloodSearch.Preview.exe --capture C:\Temp\blood-search.png
```

The capture mode opens its window offscreen, renders its own content and exits.
It does not capture other desktop windows.

## Work remaining for a Windows release

- Connect real filename indexing and native `bfd.exe` / `bgrep.exe`.
- Handle Windows paths, file locking, cancellation and index replacement.
- Implement refresh through Windows Task Scheduler.
- Add real file/folder actions and a global-hotkey integration.
- Build and test a Windows installer.

Upstream Blood provides Windows x86-64 tools. The current Python/GTK production
implementation still uses POSIX-specific behavior. The X demo shows the functional
Linux/WSL2 build, not this prototype.
