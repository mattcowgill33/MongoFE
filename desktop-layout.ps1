# Arranges the desktop to match config.json "layout": creates shortcuts for layout.add (name -> Start-menu app ID
# from Get-StartApps), then places icons column by column at the top-left of the main screen.
# Re-run after Explorer shuffles icons. Windows PowerShell 5.1: powershell -ExecutionPolicy Bypass -File desktop-layout.ps1
$D = [Environment]::GetFolderPath('Desktop')
$layout = (Get-Content "$PSScriptRoot\config.json" -Raw | ConvertFrom-Json).layout
$new = [ordered]@{}; if ($layout.add) { $layout.add.PSObject.Properties | % { $new[$_.Name] = $_.Value } }
$cols = @(foreach ($c in $layout.columns) { ,@($c.apps) })

Add-Type -TypeDefinition @'
using System; using System.Runtime.InteropServices; using System.Runtime.InteropServices.ComTypes;
public static class Desk {
  [StructLayout(LayoutKind.Sequential)] public struct POINT { public int X, Y; }
  [ComImport, Guid("000214F9-0000-0000-C000-000000000046"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface IShellLinkW { void GetPath(); void GetIDList(); void SetIDList(IntPtr pidl); }
  [ComImport, Guid("85CB6900-4D95-11CF-960C-0080C7F4EE85"), InterfaceType(ComInterfaceType.InterfaceIsDual)]
  interface IShellWindows { void s1(); void s2(); void s3(); void s4(); void s5(); void s6(); void s7(); void s8();
    [return: MarshalAs(UnmanagedType.IDispatch)] object FindWindowSW([MarshalAs(UnmanagedType.Struct)] ref object loc, [MarshalAs(UnmanagedType.Struct)] ref object root, int cls, out int hwnd, int opt); }
  [ComImport, Guid("6D5140C1-7436-11CE-8034-00AA006009FA"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface IServiceProvider { [return: MarshalAs(UnmanagedType.IUnknown)] object QueryService(ref Guid sid, ref Guid iid); }
  [ComImport, Guid("000214E2-0000-0000-C000-000000000046"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface IShellBrowser { void a1(); void a2(); void a3(); void a4(); void a5(); void a6(); void a7(); void a8(); void a9(); void a10(); void a11(); void a12();
    [return: MarshalAs(UnmanagedType.IUnknown)] object QueryActiveShellView(); }
  [ComImport, Guid("000214F2-0000-0000-C000-000000000046"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface IEnumIDList { [PreserveSig] int Next(uint celt, out IntPtr pidl, out uint fetched); }
  [DllImport("shell32.dll")] static extern int SHGetNameFromIDList(IntPtr pidl, uint sigdn, out IntPtr name);
  [ComImport, Guid("cde725b0-ccc9-4519-917e-325d72fab4ce"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface IFolderView { void b1(); void b2(); void b3(); void b4(); void b5();
    [PreserveSig] int Items(uint flags, ref Guid riid, out IntPtr ppv); void b7(); void b8();
    POINT GetItemPosition(IntPtr pidl); POINT GetSpacing(); POINT GetDefaultSpacing(); [PreserveSig] int GetAutoArrange(); void SelectItem(int i, uint f);
    void SelectAndPositionItems(uint cidl, [MarshalAs(UnmanagedType.LPArray)] IntPtr[] apidl, [MarshalAs(UnmanagedType.LPArray)] POINT[] apt, uint flags); }
  [DllImport("shell32.dll", CharSet=CharSet.Unicode)] static extern int SHParseDisplayName(string n, IntPtr bc, out IntPtr pidl, uint a, out uint o);
  [DllImport("shell32.dll")] static extern IntPtr ILFindLastID(IntPtr p);
  static IntPtr Parse(string path) { IntPtr p; uint o; int hr = SHParseDisplayName(path, IntPtr.Zero, out p, 0, out o); if (hr != 0) throw new Exception("parse failed: " + path); return p; }
  public static void MakeAppShortcut(string appId, string lnk) {
    var sl = (IShellLinkW)Activator.CreateInstance(Type.GetTypeFromCLSID(new Guid("00021401-0000-0000-C000-000000000046")));
    sl.SetIDList(Parse("shell:AppsFolder\\" + appId)); ((IPersistFile)sl).Save(lnk, true); }
  static IFolderView View() {
    var sw = (IShellWindows)Activator.CreateInstance(Type.GetTypeFromCLSID(new Guid("9BA05972-F6A8-11CF-A442-00A0C90A8F39")));
    object loc = null, root = null; int h; object disp = sw.FindWindowSW(ref loc, ref root, 8, out h, 1);
    Guid sid = new Guid("4C96BE40-915C-11CF-99D3-00AA004AE837"), iid = typeof(IShellBrowser).GUID;
    return (IFolderView)((IShellBrowser)((IServiceProvider)disp).QueryService(ref sid, ref iid)).QueryActiveShellView(); }
  public static string Place(string[] paths, int[] cols, int[] rows, int bx, int by) {
    var v = View(); if (v.GetAutoArrange() == 0) return "auto-arrange is ON";
    var sp = v.GetSpacing(); var pidls = new IntPtr[paths.Length]; var pts = new POINT[paths.Length];
    // map file path -> the view's own item id, so Public Desktop icons work too
    var ids = new System.Collections.Generic.Dictionary<string, IntPtr>(StringComparer.OrdinalIgnoreCase);
    Guid eid = typeof(IEnumIDList).GUID; IntPtr pe;
    if (v.Items(2, ref eid, out pe) == 0) { var e = (IEnumIDList)Marshal.GetObjectForIUnknown(pe); Marshal.Release(pe); IntPtr p; uint n;
      while (e.Next(1, out p, out n) == 0 && n == 1) { IntPtr s; if (SHGetNameFromIDList(p, 0x80058000, out s) == 0) { ids[Marshal.PtrToStringUni(s)] = p; Marshal.FreeCoTaskMem(s); } } }
    for (int i = 0; i < paths.Length; i++) {
      if (!ids.TryGetValue(paths[i], out pidls[i])) throw new Exception("not in desktop view: " + paths[i]);
      pts[i].X = bx + cols[i] * sp.X; pts[i].Y = by + rows[i] * sp.Y; }
    v.SelectAndPositionItems((uint)paths.Length, pidls, pts, 0x80);
    int ok = 0; for (int i = 0; i < paths.Length; i++) { var q = v.GetItemPosition(pidls[i]); if (q.X == pts[i].X && q.Y == pts[i].Y) ok++; }
    return ok + "/" + paths.Length + " icons at their target spot (spacing " + sp.X + "x" + sp.Y + ")"; }
}
'@

$wanted = @($cols | % { $_ })  # only re-create shortcuts that are still in a column (deleted ones stay deleted)
foreach ($k in $new.Keys) { $lnk = Join-Path $D "$k.lnk"; if ($k -in $wanted -and -not (Test-Path $lnk)) { try { [Desk]::MakeAppShortcut($new[$k], $lnk); "added $k" } catch { "FAILED $k : $($_.Exception.Message)" } } }
Start-Sleep 2
$paths=@(); $cs=@(); $rs=@()
for ($c = 0; $c -lt $cols.Count; $c++) { for ($r = 0; $r -lt $cols[$c].Count; $r++) {
  $p = Get-ChildItem $D, "$env:PUBLIC\Desktop" | ? { ($_.PSIsContainer -or $_.Extension -in '.lnk','.url','.exe') -and ($(if ($_.PSIsContainer) { $_.Name } else { $_.BaseName })) -eq $cols[$c][$r] } | Select -First 1
  if ($p) { $paths += $p.FullName; $cs += $c; $rs += $r } else { "missing on desktop: $($cols[$c][$r])" } } }
Add-Type -AssemblyName System.Windows.Forms
$vs = [System.Windows.Forms.SystemInformation]::VirtualScreen
[Desk]::Place([string[]]$paths, [int[]]$cs, [int[]]$rs, (-$vs.Left + 20), (-$vs.Top + 10))
"unplaced desktop items: " + ((Get-ChildItem $D, "$env:PUBLIC\Desktop" | ? { ($_.PSIsContainer -or $_.Extension -in '.lnk','.url','.exe') -and $_.FullName -notin $paths }).Name -join ', ')
