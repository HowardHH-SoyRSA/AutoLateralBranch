@echo off
setlocal
pushd "%~dp0.." || exit /b 1
set "compiler=%SystemRoot%\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if not exist "%compiler%" (
  echo Microsoft .NET Framework 4 with its 64-bit compiler is required.
  popd
  exit /b 1
)
for %%E in (CPU GPU) do (
  "%compiler%" /nologo /platform:x64 /target:winexe /optimize+ /define:%%E /out:"%%E\BranchAngle %%E.exe" /reference:System.IO.Compression.FileSystem.dll /reference:System.Windows.Forms.dll windows\Launcher.cs
  if errorlevel 1 (
    popd
    exit /b 1
  )
)
popd
echo Built both Windows launchers.
