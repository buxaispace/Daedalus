#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
export DOTNET_ROOT="${DOTNET_ROOT:-/tmp/dotnet-sdk}"
export PATH="$DOTNET_ROOT:$PATH"
CONFIGURATION="${1:-Release}"
dotnet test "$ROOT/Daedalus.Gtag.sln" -c "$CONFIGURATION"
dotnet publish "$ROOT/src/Daedalus.Gtag.Plugin/Daedalus.Gtag.Plugin.csproj" -c "$CONFIGURATION" -o "$ROOT/dist"
mkdir -p "$ROOT/dist/plugins/Daedalus"
cp -f "$ROOT/dist/Daedalus.dll" "$ROOT/dist/plugins/Daedalus/" || true
cp -f "$ROOT/dist/Daedalus.Gtag.Core.dll" "$ROOT/dist/plugins/Daedalus/" || true
cp -f "$ROOT/assets/logo.png" "$ROOT/dist/plugins/Daedalus/"
cp -R "$ROOT/assets/fonts" "$ROOT/dist/plugins/Daedalus/"
echo "Built $ROOT/dist"
