/**
 * 跨平台「仅可见窗口」检测器（Visible-Window-Only）。
 *
 * 原则：绝不扫描后台驻留/托盘/服务进程，避免微信后台进程、更新器等误报。
 * - Windows：Win32 EnumWindows + IsWindowVisible + DwmGetWindowAttribute(DWMWA_CLOAKED)（UTF-8 输出）
 * - macOS：原生 JXA (osascript -l JavaScript) 调用 CoreGraphics CGWindowListCopyWindowInfo
 *   （零 Xcode 依赖、单次扫描 ~90ms，仅取屏幕可见的 layer=0 顶层窗口并过滤系统合成层）
 * - Linux X11：_NET_CLIENT_LIST + _NET_WM_PID + _NET_WM_STATE（过滤 _NET_WM_STATE_HIDDEN）
 * - Linux Wayland：显式上报 detector_status = 'UNSUPPORTED'，绝不伪造正常绿灯。
 */
import { execFile } from 'node:child_process'
import { readFile } from 'node:fs/promises'
import { promisify } from 'node:util'
import type {
  ForbiddenAppRule,
  VisibleWindowInfo,
  WindowRuleMatch,
  WindowScanResult,
} from '@sgu-acw/contest-protocol'

const execFileAsync = promisify(execFile)

const WINDOWS_PS_SCRIPT = `
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$code = @"
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Text;

public class VisibleWindowEnumerator {
    public delegate bool EnumWindowsProc(IntPtr hWnd, IntPtr lParam);

    [DllImport("user32.dll")]
    public static extern bool EnumWindows(EnumWindowsProc lpEnumFunc, IntPtr lParam);

    [DllImport("user32.dll")]
    public static extern bool IsWindowVisible(IntPtr hWnd);

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    public static extern int GetWindowText(IntPtr hWnd, StringBuilder lpString, int nMaxCount);

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    public static extern int GetWindowTextLength(IntPtr hWnd);

    [DllImport("user32.dll")]
    public static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint lpdwProcessId);

    [DllImport("user32.dll")]
    public static extern bool GetWindowRect(IntPtr hWnd, out RECT lpRect);

    [DllImport("dwmapi.dll")]
    public static extern int DwmGetWindowAttribute(IntPtr hwnd, int dwAttribute, out int pvAttribute, int cbAttribute);

    [StructLayout(LayoutKind.Sequential)]
    public struct RECT { public int Left; public int Top; public int Right; public int Bottom; }

    public class WinItem {
        public int pid;
        public string process_name;
        public string title;
    }

    public static List<WinItem> ListVisible() {
        var result = new List<WinItem>();
        EnumWindows((hWnd, lParam) => {
            if (!IsWindowVisible(hWnd)) return true;
            int cloaked = 0;
            if (DwmGetWindowAttribute(hWnd, 14, out cloaked, Marshal.SizeOf(typeof(int))) == 0 && cloaked != 0) {
                return true;
            }
            RECT rect;
            if (!GetWindowRect(hWnd, out rect) || (rect.Right - rect.Left) <= 1 || (rect.Bottom - rect.Top) <= 1) {
                return true;
            }
            int len = GetWindowTextLength(hWnd);
            if (len <= 0) return true;
            var sb = new StringBuilder(len + 1);
            GetWindowText(hWnd, sb, sb.Capacity);
            string title = sb.ToString().Trim();
            if (string.IsNullOrEmpty(title)) return true;

            uint pid = 0;
            GetWindowThreadProcessId(hWnd, out pid);
            string procName = "";
            try { procName = Process.GetProcessById((int)pid).ProcessName; } catch {}
            result.Add(new WinItem { pid = (int)pid, process_name = procName, title = title });
            return true;
        }, IntPtr.Zero);
        return result;
    }
}
"@
Add-Type -TypeDefinition $code -Language CSharp | Out-Null
$windows = [VisibleWindowEnumerator]::ListVisible()
if (Get-Command ConvertTo-Json -ErrorAction SilentlyContinue) {
  $windows | ConvertTo-Json -Compress
} else {
  Add-Type -AssemblyName System.Web.Extensions
  $serializer = New-Object System.Web.Script.Serialization.JavaScriptSerializer
  $serializer.Serialize($windows)
}
`

const MACOS_JXA_SCRIPT = `
ObjC.import("CoreGraphics");
ObjC.import("Foundation");
const skipOwners = new Set([
  "WindowManager",
  "Window Server",
  "Dock",
  "Control Center",
  "Notification Center",
  "Spotlight",
  "SystemUIServer"
]);
const opts = $.kCGWindowListOptionOnScreenOnly | $.kCGWindowListExcludeDesktopElements;
const cfArr = $.CGWindowListCopyWindowInfo(opts, $.kCGNullWindowID);
const list = cfArr ? (ObjC.deepUnwrap(ObjC.castRefToObject(cfArr)) || []) : [];
const rows = [];
for (const info of list) {
  if ((info.kCGWindowLayer || 0) !== 0) continue;
  if ((info.kCGWindowAlpha || 0) <= 0) continue;
  const b = info.kCGWindowBounds || {};
  if ((b.Width || 0) <= 1 || (b.Height || 0) <= 1) continue;
  const owner = String(info.kCGWindowOwnerName || "").trim();
  const title = String(info.kCGWindowName || "").trim();
  const pid = Number(info.kCGWindowOwnerPID || 0);
  if (skipOwners.has(owner)) continue;
  if (!owner && !title) continue;
  rows.push({ pid, process_name: owner, title });
}
JSON.stringify(rows);
`

async function detectWindows(): Promise<{ windows: VisibleWindowInfo[]; detail: string }> {
  const { stdout } = await execFileAsync(
    'powershell.exe',
    ['-NoProfile', '-NonInteractive', '-Command', WINDOWS_PS_SCRIPT],
    { timeout: 6000, maxBuffer: 2 * 1024 * 1024 },
  )
  const trimmed = stdout.trim()
  if (!trimmed) return { windows: [], detail: 'Win32 EnumWindows + DWMWA_CLOAKED' }
  const parsed = JSON.parse(trimmed) as
    | { pid: number; process_name: string; title: string }
    | Array<{ pid: number; process_name: string; title: string }>
  const arr = Array.isArray(parsed) ? parsed : [parsed]
  return {
    windows: arr.map((w) => ({
      pid: Number(w.pid || 0),
      process_name: String(w.process_name || ''),
      title: String(w.title || ''),
      platform: 'win32',
    })),
    detail: 'Win32 EnumWindows + IsWindowVisible + DWMWA_CLOAKED',
  }
}

async function detectMacOS(): Promise<{ windows: VisibleWindowInfo[]; detail: string }> {
  const { stdout } = await execFileAsync(
    '/usr/bin/osascript',
    ['-l', 'JavaScript', '-e', MACOS_JXA_SCRIPT],
    { timeout: 5000, maxBuffer: 2 * 1024 * 1024 },
  )
  const parsed = JSON.parse(stdout.trim() || '[]') as Array<{
    pid: number
    process_name: string
    title: string
  }>
  return {
    windows: parsed.map((w) => ({
      pid: Number(w.pid || 0),
      process_name: String(w.process_name || ''),
      title: String(w.title || ''),
      platform: 'darwin',
    })),
    detail: 'macOS CGWindowListCopyWindowInfo (JXA)',
  }
}

async function detectLinuxX11(): Promise<{ windows: VisibleWindowInfo[]; detail: string }> {
  const { stdout } = await execFileAsync('xprop', ['-root', '_NET_CLIENT_LIST'], { timeout: 4000 })
  const match = stdout.match(/window id #\s*(.+)$/i)
  if (!match) return { windows: [], detail: 'Linux X11 _NET_CLIENT_LIST' }
  const ids = match[1]
    .split(',')
    .map((s) => s.trim())
    .filter((s) => /^0x[0-9a-fA-F]+$/.test(s))

  const windows: VisibleWindowInfo[] = []
  for (const wid of ids.slice(0, 80)) {
    try {
      const { stdout: props } = await execFileAsync(
        'xprop',
        ['-id', wid, '_NET_WM_PID', '_NET_WM_NAME', 'WM_NAME', '_NET_WM_STATE'],
        { timeout: 1500 },
      )
      if (props.includes('_NET_WM_STATE_HIDDEN')) continue
      const pidMatch = props.match(/_NET_WM_PID\(CARDINAL\)\s*=\s*(\d+)/)
      const pid = pidMatch ? Number(pidMatch[1]) : 0
      const nameMatch =
        props.match(/_NET_WM_NAME\([^)]+\)\s*=\s*"([^"]*)"/) ||
        props.match(/WM_NAME\([^)]+\)\s*=\s*"([^"]*)"/)
      const title = nameMatch ? nameMatch[1].trim() : ''
      let procName = ''
      if (pid > 0) {
        try {
          procName = (await readFile(`/proc/${pid}/comm`, 'utf8')).trim()
        } catch {
          procName = ''
        }
      }
      if (procName || title) {
        windows.push({ pid, process_name: procName, title, platform: 'linux' })
      }
    } catch {
      // 跳过扫描瞬间已关闭的窗口
    }
  }
  return { windows, detail: 'Linux X11 _NET_CLIENT_LIST + _NET_WM_PID' }
}

export function evaluateWindowRules(
  windows: VisibleWindowInfo[],
  rules: ForbiddenAppRule[],
  excludePid: number = process.pid,
): WindowRuleMatch[] {
  const matches: WindowRuleMatch[] = []
  const seen = new Set<string>()

  for (const win of windows) {
    if (excludePid > 0 && win.pid === excludePid) continue
    const procLower = win.process_name.toLowerCase()
    const titleLower = win.title.toLowerCase()
    for (const rule of rules) {
      const procHit = rule.process_patterns.some((p) => p && procLower.includes(p.toLowerCase()))
      const titleHit = rule.title_patterns.some((p) => p && titleLower.includes(p.toLowerCase()))
      if (!procHit && !titleHit) continue
      const key = `${rule.id}|${win.pid}|${win.process_name}|${win.title}`
      if (seen.has(key)) continue
      seen.add(key)
      matches.push({
        rule_id: rule.id,
        rule_label: rule.label,
        severity: rule.severity,
        pid: win.pid,
        process_name: win.process_name,
        title: win.title,
      })
    }
  }
  return matches
}

export async function scanVisibleWindows(rules: ForbiddenAppRule[]): Promise<WindowScanResult> {
  const capturedAt = new Date().toISOString()

  if (process.platform === 'linux') {
    const isWayland =
      process.env.XDG_SESSION_TYPE?.toLowerCase() === 'wayland' || Boolean(process.env.WAYLAND_DISPLAY)
    if (isWayland) {
      return {
        captured_at: capturedAt,
        detector_status: 'UNSUPPORTED',
        detector_detail: 'Wayland 会话隔离窗口列表，无法枚举其他应用可见窗口（已诚实上报 UNSUPPORTED）',
        visible_count: 0,
        windows: [],
        matches: [],
      }
    }
  }

  try {
    let result: { windows: VisibleWindowInfo[]; detail: string }
    if (process.platform === 'win32') {
      result = await detectWindows()
    } else if (process.platform === 'darwin') {
      result = await detectMacOS()
    } else if (process.platform === 'linux') {
      result = await detectLinuxX11()
    } else {
      return {
        captured_at: capturedAt,
        detector_status: 'UNSUPPORTED',
        detector_detail: `不支持的操作系统平台：${process.platform}`,
        visible_count: 0,
        windows: [],
        matches: [],
      }
    }

    const filtered = result.windows.filter((w) => w.pid !== process.pid)
    const matches = evaluateWindowRules(filtered, rules, process.pid)
    return {
      captured_at: capturedAt,
      detector_status: 'OK',
      detector_detail: result.detail,
      visible_count: filtered.length,
      windows: filtered,
      matches,
    }
  } catch (err) {
    return {
      captured_at: capturedAt,
      detector_status: 'ERROR',
      detector_detail: err instanceof Error ? err.message : String(err),
      visible_count: 0,
      windows: [],
      matches: [],
    }
  }
}
