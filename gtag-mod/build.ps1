$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Configuration = if ($args[0]) { $args[0] } else { "Release" }
dotnet test "$Root\Daedalus.Gtag.sln" -c $Configuration
dotnet publish "$Root\src\Daedalus.Gtag.Plugin\Daedalus.Gtag.Plugin.csproj" -c $Configuration -o "$Root\dist"
New-Item -ItemType Directory -Force -Path "$Root\dist\plugins\Daedalus" | Out-Null
Copy-Item "$Root\dist\Daedalus.dll" "$Root\dist\plugins\Daedalus\" -ErrorAction SilentlyContinue
Copy-Item "$Root\dist\Daedalus.Gtag.Core.dll" "$Root\dist\plugins\Daedalus\" -ErrorAction SilentlyContinue
Copy-Item "$Root\assets\logo.png" "$Root\dist\plugins\Daedalus\"
Copy-Item "$Root\assets\fonts" "$Root\dist\plugins\Daedalus\fonts" -Recurse -Force
Write-Host "Built $Root\dist"
