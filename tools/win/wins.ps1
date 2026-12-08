param([string]$Name = 'DromEd')
Add-Type @"
using System; using System.Text; using System.Collections.Generic; using System.Runtime.InteropServices;
public class W { public delegate bool EP(IntPtr h, IntPtr l);
[DllImport("user32.dll")] public static extern bool EnumWindows(EP cb, IntPtr l);
[DllImport("user32.dll")] public static extern int GetWindowThreadProcessId(IntPtr h, out int pid);
[DllImport("user32.dll")] public static extern int GetWindowText(IntPtr h, StringBuilder s, int n);
[DllImport("user32.dll")] public static extern int GetClassName(IntPtr h, StringBuilder s, int n);
[DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
public static List<string> List(int pid) { var r = new List<string>();
  EnumWindows((h, l) => { int id; GetWindowThreadProcessId(h, out id);
    if (id == pid && IsWindowVisible(h)) { var t = new StringBuilder(256); var c = new StringBuilder(256);
      GetWindowText(h, t, 256); GetClassName(h, c, 256); r.Add(h + " [" + c + "] " + t); } return true; }, IntPtr.Zero);
  return r; } }
"@
foreach ($p in Get-Process $Name -ErrorAction SilentlyContinue) { [W]::List($p.Id) }
