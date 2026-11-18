$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Configuration = if ($args[0]) { $args[0] } else { "Release" }
dotnet test "$Root\Daedalus.Gtag.sln" -c $Configuration
dotnet publish "$Root\src\Daedalus.Gtag.Plugin\Daedalus.Gtag.Plugin.csproj" -c $Configuration -o "$Root\dist\out" `
  -p:CopyLocalLockFileAssemblies=false
Remove-Item -Recurse -Force "$Root\dist\plugins" -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force -Path "$Root\dist\plugins\Daedalus" | Out-Null
Copy-Item "$Root\src\Daedalus.Gtag.Plugin\bin\$Configuration\netstandard2.1\Daedalus.dll" "$Root\dist\Daedalus.dll"
Copy-Item "$Root\src\Daedalus.Gtag.Core\bin\$Configuration\netstandard2.1\Daedalus.Gtag.Core.dll" "$Root\dist\Daedalus.Gtag.Core.dll"
Copy-Item "$Root\dist\Daedalus.dll" "$Root\dist\plugins\Daedalus\"
Copy-Item "$Root\dist\Daedalus.Gtag.Core.dll" "$Root\dist\plugins\Daedalus\"
Copy-Item "$Root\assets\logo.png" "$Root\dist\plugins\Daedalus\"
Copy-Item "$Root\assets\fonts" "$Root\dist\plugins\Daedalus\fonts" -Recurse -Force
Remove-Item -Recurse -Force "$Root\dist\out" -ErrorAction SilentlyContinue
dotnet run --project "$Root\tools\CheckBepInExRef\CheckBepInExRef.csproj" -c Release -- "$Root\dist\Daedalus.dll"
Write-Host "Built $Root\dist"
