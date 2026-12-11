"""Creates 'Tin' shortcuts on the Desktop and in the Start menu. Run by Install Tin.bat."""
import os
import subprocess
import sys

here = os.path.dirname(os.path.abspath(__file__))
pythonw = os.path.join(here, ".venv", "Scripts", "pythonw.exe")
main = os.path.join(here, "main.py")
icon = os.path.join(here, "assets", "tin_dark.ico")


def ps_quote(s):
    return "'" + s.replace("'", "''") + "'"


script = f"""
$ws = New-Object -ComObject WScript.Shell
$dirs = @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))
foreach ($d in $dirs) {{
  $s = $ws.CreateShortcut((Join-Path $d 'Tin.lnk'))
  $s.TargetPath = {ps_quote(pythonw)}
  $s.Arguments = {ps_quote('"' + main + '"')}
  $s.WorkingDirectory = {ps_quote(here)}
  $s.IconLocation = {ps_quote(icon)}
  $s.Description = 'Tin - AI assistant'
  $s.Save()
}}
"""
r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script])

# Give the shortcuts the same taskbar identity as the running app, so pinning works nicely.
APP_ID = "NixBuddy.Nix.Assistant"  # unchanged since the rename, so the pinned taskbar icon keeps working
aumid_script = r"""
$code = @'
using System;
using System.Runtime.InteropServices;
[ComImport, Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IPropertyStore {
  int GetCount(out uint c); int GetAt(uint i, out PROPERTYKEY k);
  int GetValue(ref PROPERTYKEY k, [Out] PROPVARIANT v); int SetValue(ref PROPERTYKEY k, [In] PROPVARIANT v); int Commit();
}
[StructLayout(LayoutKind.Sequential, Pack = 4)]
public struct PROPERTYKEY { public Guid fmtid; public uint pid; }
[StructLayout(LayoutKind.Sequential)]
public class PROPVARIANT { public ushort vt; ushort r1, r2, r3; public IntPtr p; public int p2;
  public PROPVARIANT(string s) { vt = 31; p = Marshal.StringToCoTaskMemUni(s); } }
public static class Aumid {
  [DllImport("shell32.dll", CharSet = CharSet.Unicode, PreserveSig = false)]
  static extern void SHGetPropertyStoreFromParsingName(string path, IntPtr bc, int flags, ref Guid iid, out IPropertyStore ps);
  public static void Set(string lnk, string id) {
    Guid iid = new Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99"); IPropertyStore ps;
    SHGetPropertyStoreFromParsingName(lnk, IntPtr.Zero, 2, ref iid, out ps);
    PROPERTYKEY k = new PROPERTYKEY(); k.fmtid = new Guid("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3"); k.pid = 5;
    ps.SetValue(ref k, new PROPVARIANT(id)); ps.Commit(); Marshal.ReleaseComObject(ps);
  }
}
'@
Add-Type -TypeDefinition $code
foreach ($d in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) {
  $l = Join-Path $d 'Tin.lnk'
  if (Test-Path $l) { [Aumid]::Set($l, 'APPID') }
}
""".replace("APPID", APP_ID)
try:
    subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", aumid_script], timeout=60)
except Exception:
    pass  # shortcuts still work; the pinned icon may just show as a separate taskbar button
sys.exit(r.returncode)
