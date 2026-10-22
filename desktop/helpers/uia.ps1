param(
  [ValidateSet("snapshot", "invoke", "setvalue", "select", "focus")]
  [string]$Action = "snapshot",
  [string]$RuntimeId = "",
  [string]$Text = "",
  [string]$Option = ""
)
$ErrorActionPreference = "Stop"
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes

$Interactive = @(
  [System.Windows.Automation.ControlType]::Button,
  [System.Windows.Automation.ControlType]::Edit,
  [System.Windows.Automation.ControlType]::ComboBox,
  [System.Windows.Automation.ControlType]::ListItem,
  [System.Windows.Automation.ControlType]::Hyperlink,
  [System.Windows.Automation.ControlType]::CheckBox,
  [System.Windows.Automation.ControlType]::RadioButton,
  [System.Windows.Automation.ControlType]::MenuItem,
  [System.Windows.Automation.ControlType]::TabItem,
  [System.Windows.Automation.ControlType]::Slider,
  [System.Windows.Automation.ControlType]::Spinner,
  [System.Windows.Automation.ControlType]::SplitButton,
  [System.Windows.Automation.ControlType]::TreeItem,
  [System.Windows.Automation.ControlType]::DataItem,
  [System.Windows.Automation.ControlType]::Document,
  [System.Windows.Automation.ControlType]::Calendar
)

function Get-FocusedWindow {
  $walker = [System.Windows.Automation.TreeWalker]::ControlViewWalker
  $cur = [System.Windows.Automation.AutomationElement]::FocusedElement
  if (-not $cur) { return [System.Windows.Automation.AutomationElement]::RootElement }
  $guard = 0
  while ($cur -and $guard -lt 30) {
    if ($cur.Current.ControlType -eq [System.Windows.Automation.ControlType]::Window) { return $cur }
    $parent = $walker.GetParent($cur)
    if (-not $parent) { return $cur }
    $cur = $parent
    $guard++
  }
  return $cur
}

function Get-RuntimeKey($el) {
  try { return (($el.GetRuntimeId()) -join ",") } catch { return "" }
}

function Find-ByRuntimeId($root, $wanted) {
  $walker = [System.Windows.Automation.TreeWalker]::ControlViewWalker
  $stack = New-Object System.Collections.Stack
  $stack.Push($root)
  $seen = 0
  while ($stack.Count -gt 0 -and $seen -lt 4000) {
    $node = $stack.Pop()
    $seen++
    if ((Get-RuntimeKey $node) -eq $wanted) { return $node }
    $child = $walker.GetFirstChild($node)
    while ($child) {
      $stack.Push($child)
      $child = $walker.GetNextSibling($child)
    }
  }
  return $null
}

function Test-Pattern($el, $pattern) {
  $out = $null
  return $el.TryGetCurrentPattern($pattern, [ref]$out)
}

if ($Action -ne "snapshot") {
  $root = Get-FocusedWindow
  $target = Find-ByRuntimeId $root $RuntimeId
  if (-not $target) {
    @{ ok = $false; error = "Element is no longer in the focused window." } | ConvertTo-Json -Compress
    exit 0
  }
  if ($Action -eq "invoke" -or $Action -eq "focus") {
    $pat = $null
    if ($target.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$pat)) {
      $pat.Invoke()
      @{ ok = $true; via = "invoke" } | ConvertTo-Json -Compress
      exit 0
    }
    $target.SetFocus()
    @{ ok = $true; via = "focus" } | ConvertTo-Json -Compress
    exit 0
  }
  if ($Action -eq "setvalue") {
    $pat = $null
    if ($target.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$pat)) {
      $pat.SetValue($Text)
      @{ ok = $true; via = "value" } | ConvertTo-Json -Compress
      exit 0
    }
    @{ ok = $false; error = "This control has no Value pattern." } | ConvertTo-Json -Compress
    exit 0
  }
  if ($Action -eq "select") {
    $walker = [System.Windows.Automation.TreeWalker]::ControlViewWalker
    $child = $walker.GetFirstChild($target)
    while ($child) {
      $name = ""
      try { $name = [string]$child.Current.Name } catch { $name = "" }
      if ($name -eq $Option) {
        $sel = $null
        if ($child.TryGetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern, [ref]$sel)) {
          $sel.Select()
          @{ ok = $true; via = "selection" } | ConvertTo-Json -Compress
          exit 0
        }
      }
      $child = $walker.GetNextSibling($child)
    }
    $selSelf = $null
    if ($target.TryGetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern, [ref]$selSelf)) {
      $selSelf.Select()
      @{ ok = $true; via = "selection" } | ConvertTo-Json -Compress
      exit 0
    }
    @{ ok = $false; error = "Option was not found." } | ConvertTo-Json -Compress
    exit 0
  }
}

$root = Get-FocusedWindow
$proc = ""
try { $proc = [string]$root.Current.ProcessId } catch { $proc = "" }
$procName = ""
try {
  if ($proc) { $procName = (Get-Process -Id ([int]$proc) -ErrorAction SilentlyContinue).ProcessName }
} catch { $procName = "" }
$walker = [System.Windows.Automation.TreeWalker]::ControlViewWalker
$stack = New-Object System.Collections.Stack
$stack.Push(@{ Node = $root; Depth = 0 })
$items = New-Object System.Collections.Generic.List[object]
$seen = 0
while ($stack.Count -gt 0 -and $items.Count -lt 80 -and $seen -lt 2500) {
  $frame = $stack.Pop()
  $node = $frame.Node
  $depth = $frame.Depth
  $seen++
  if ($depth -gt 0) {
    $cur = $null
    try { $cur = $node.Current } catch { $cur = $null }
    if ($cur -and -not $cur.IsOffscreen) {
      $interactive = $false
      foreach ($kind in $Interactive) { if ($cur.ControlType -eq $kind) { $interactive = $true; break } }
      $name = ""
      try { $name = [string]$cur.Name } catch { $name = "" }
      if ($interactive -or ($name -and $cur.ControlType -ne [System.Windows.Automation.ControlType]::Pane)) {
        $rect = $cur.BoundingRectangle
        $value = ""
        $vp = $null
        if ($node.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$vp)) {
          try { $value = [string]$vp.Current.Value } catch { $value = "" }
        }
        if ($rect.Width -ge 2 -and $rect.Height -ge 2 -and ($interactive -or $name)) {
          $items.Add([ordered]@{
            id = ("e" + ($items.Count + 1))
            key = (Get-RuntimeKey $node)
            role = [string]$cur.ControlType.ProgrammaticName
            name = $name.Substring(0, [Math]::Min(120, $name.Length))
            value = $(if ($value.Length -gt 120) { $value.Substring(0, 120) } else { $value })
            bounds = @([int]$rect.X, [int]$rect.Y, [int]$rect.Width, [int]$rect.Height)
            interactive = [bool]$interactive
            source = "uia"
          })
        }
      }
    }
  }
  if ($depth -lt 10) {
    $child = $walker.GetFirstChild($node)
    $kids = @()
    while ($child) { $kids += $child; $child = $walker.GetNextSibling($child) }
    for ($i = $kids.Count - 1; $i -ge 0; $i--) { $stack.Push(@{ Node = $kids[$i]; Depth = $depth + 1 }) }
  }
}
$roles = @{}
foreach ($item in $items) {
  $role = [string]$item.role
  $role = $role -replace "ControlType\.", ""
  $item.role = $role.ToLower()
}
$unhelpful = ($items.Count -lt 2)
@{
  process = $procName
  elements = $items
  unhelpful = $unhelpful
} | ConvertTo-Json -Compress -Depth 6
