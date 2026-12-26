# Give the focus to the desktop, so that no game window has it (injected mouse input is ignored by the foreground game).
# Windows may refuse SetForegroundWindow to a background process and say nothing; then go through the input queue of the window
# that has the focus. Prints "unfocused" or "FAIL ..." with the window that kept it.
Add-Type @"
using System; using System.Runtime.InteropServices;
public class Uf { [DllImport("user32.dll")] public static extern IntPtr GetShellWindow();
 [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
 [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
 [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint p);
 [DllImport("user32.dll")] static extern bool AttachThreadInput(uint a, uint b, bool on);
 [DllImport("kernel32.dll")] static extern uint GetCurrentThreadId();
 public static void Through(IntPtr fg) { uint p, t = GetWindowThreadProcessId(fg, out p), me = GetCurrentThreadId();
  bool on = AttachThreadInput(me, t, true); SetForegroundWindow(GetShellWindow()); if (on) AttachThreadInput(me, t, false); } }
"@
function Front { $p = 0; $h = [Uf]::GetForegroundWindow(); [void][Uf]::GetWindowThreadProcessId($h, [ref]$p)
  (Get-Process -Id $p -ErrorAction SilentlyContinue).ProcessName }
(New-Object -ComObject WScript.Shell).AppActivate("Program Manager") | Out-Null
[Uf]::SetForegroundWindow([Uf]::GetShellWindow()) | Out-Null
for ($i = 0; $i -lt 5 -and (Front) -eq 'Thief2MP'; $i++) {
  [Uf]::Through([Uf]::GetForegroundWindow()); Start-Sleep -Milliseconds 100 }
if ((Front) -eq 'Thief2MP') { "FAIL a game window kept the focus: its menu clicks will be ignored" } else { "unfocused" }
