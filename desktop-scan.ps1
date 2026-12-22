# Prints the desktop's shortcuts and where each sits, as JSON: [{ name, file, x, y }] plus the grid spacing.
# Used by app.py so the launcher's categories follow the desktop columns. Run with Windows PowerShell 5.1.
# Walks the items of the live desktop view, so icons from the user AND the Public desktop are both found.
param([string]$Desktop = '')  # unused, kept so existing callers still work
Add-Type -TypeDefinition @'
using System; using System.Collections.Generic; using System.Runtime.InteropServices;
public static class DeskScan {
  [StructLayout(LayoutKind.Sequential)] public struct POINT { public int X, Y; }
  [ComImport, Guid("85CB6900-4D95-11CF-960C-0080C7F4EE85"), InterfaceType(ComInterfaceType.InterfaceIsDual)]
  interface IShellWindows { void s1(); void s2(); void s3(); void s4(); void s5(); void s6(); void s7(); void s8();
    [return: MarshalAs(UnmanagedType.IDispatch)] object FindWindowSW([MarshalAs(UnmanagedType.Struct)] ref object loc, [MarshalAs(UnmanagedType.Struct)] ref object root, int cls, out int hwnd, int opt); }
  [ComImport, Guid("6D5140C1-7436-11CE-8034-00AA006009FA"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface IServiceProvider { [return: MarshalAs(UnmanagedType.IUnknown)] object QueryService(ref Guid sid, ref Guid iid); }
  [ComImport, Guid("000214E2-0000-0000-C000-000000000046"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface IShellBrowser { void a1(); void a2(); void a3(); void a4(); void a5(); void a6(); void a7(); void a8(); void a9(); void a10(); void a11(); void a12();
    [return: MarshalAs(UnmanagedType.IUnknown)] object QueryActiveShellView(); }
  [ComImport, Guid("cde725b0-ccc9-4519-917e-325d72fab4ce"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface IFolderView { void b1(); void b2(); void b3(); void b4(); void b5();
    [PreserveSig] int Items(uint flags, ref Guid riid, out IntPtr ppv); void b7(); void b8();
    [PreserveSig] int GetItemPosition(IntPtr pidl, out POINT pt); POINT GetSpacing(); }
  [ComImport, Guid("000214F2-0000-0000-C000-000000000046"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface IEnumIDList { [PreserveSig] int Next(uint celt, out IntPtr pidl, out uint fetched); }
  [DllImport("shell32.dll")] static extern int SHGetNameFromIDList(IntPtr pidl, uint sigdn, out IntPtr name);
  public class Item { public string file; public int x, y; }
  public static POINT Spacing;
  public static List<Item> Scan() {
    var sw = (IShellWindows)Activator.CreateInstance(Type.GetTypeFromCLSID(new Guid("9BA05972-F6A8-11CF-A442-00A0C90A8F39")));
    object loc = null, root = null; int h; object disp = sw.FindWindowSW(ref loc, ref root, 8, out h, 1);
    Guid sid = new Guid("4C96BE40-915C-11CF-99D3-00AA004AE837"), iid = typeof(IShellBrowser).GUID;
    var v = (IFolderView)((IShellBrowser)((IServiceProvider)disp).QueryService(ref sid, ref iid)).QueryActiveShellView();
    Spacing = v.GetSpacing();
    var list = new List<Item>(); Guid eid = typeof(IEnumIDList).GUID; IntPtr pe;
    if (v.Items(2 /* SVGIO_ALLVIEW */, ref eid, out pe) != 0) return list;
    var e = (IEnumIDList)Marshal.GetObjectForIUnknown(pe); Marshal.Release(pe);
    IntPtr pidl; uint n;
    while (e.Next(1, out pidl, out n) == 0 && n == 1) {
      IntPtr s; POINT pt;  // desktop children are absolute pidls (the desktop is the namespace root)
      if (SHGetNameFromIDList(pidl, 0x80058000 /* SIGDN_FILESYSPATH */, out s) == 0) {
        string path = Marshal.PtrToStringUni(s); Marshal.FreeCoTaskMem(s);
        if (v.GetItemPosition(pidl, out pt) == 0) list.Add(new Item { file = path, x = pt.X, y = pt.Y });
      }
      Marshal.FreeCoTaskMem(pidl);
    }
    return list; }
}
'@
$shell = New-Object -ComObject WScript.Shell
$items = foreach ($i in [DeskScan]::Scan()) {
  $dir = [IO.Directory]::Exists($i.file)  # folders keep their full name ("v1.2 stuff" has no extension to drop)
  if ($dir -or [IO.Path]::GetExtension($i.file) -in '.lnk', '.url', '.exe') {
    [pscustomobject]@{ name = $(if ($dir) { [IO.Path]::GetFileName($i.file) } else { [IO.Path]::GetFileNameWithoutExtension($i.file) }); file = $i.file; x = $i.x; y = $i.y
      target = $(if (-not $dir -and $i.file -like '*.lnk') { try { $shell.CreateShortcut($i.file).TargetPath } catch { '' } } else { '' }) } }
}
@{ spacing = @([DeskScan]::Spacing.X, [DeskScan]::Spacing.Y); items = @($items) } | ConvertTo-Json -Depth 4 -Compress
