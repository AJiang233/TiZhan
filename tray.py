"""Win32 notification area. Window and popup live on one message-pump thread."""
import ctypes
from ctypes import wintypes
import logging
import threading
import webbrowser

import win32con as c
import win32gui as gui

NOTIFY = c.WM_APP + 1
REFRESH = c.WM_APP + 2


def stack_icon():
    create = ctypes.windll.user32.CreateIcon
    create.restype = wintypes.HICON
    create.argtypes = [wintypes.HINSTANCE, ctypes.c_int, ctypes.c_int, ctypes.c_byte,
                       ctypes.c_byte, ctypes.c_void_p, ctypes.c_void_p]
    pixels = bytearray()
    for y in range(32):
        for x in range(32):
            distance = abs(x - 15.5)
            top = distance * .48 + 3
            line = 16 - distance * .48
            stack = distance < 14 and (top <= y <= line or
                    line+2 <= y <= line+5 or line+7 <= y <= line+10)
            pixels.extend((191, 228, 82, 255) if stack else (48, 41, 16, 255))
    return create(None, 32, 32, 1, 32, bytes(128), bytes(pixels))


class Tray:
    def __init__(self, server, loop, url):
        self.server, self.loop, self.url = server, loop, url
        self.thread = threading.Thread(target=self.run, name="TiZhan tray", daemon=True)
        self.window = None
        self.started = threading.Event()

    def start(self):
        self.thread.start()
        self.started.wait(2)

    def update(self, action):
        status = "已暂停" if self.server.paused else "运行中"
        gui.Shell_NotifyIcon(action, (self.window, 1, gui.NIF_ICON | gui.NIF_MESSAGE | gui.NIF_TIP,
                                      NOTIFY, self.icon, f"题栈 · {status} · {self.url}"))

    def refresh(self):
        if self.window:
            gui.PostMessage(self.window, REFRESH, 0, 0)

    def close(self):
        if self.window:
            gui.PostMessage(self.window, c.WM_CLOSE, 0, 0)
        self.thread.join(2)

    def menu(self):
        menu = gui.CreatePopupMenu()
        try:
            items = ["搜题工作台", "服务设置", "详细看板", "本地题库", "费用统计", "",
                     "恢复服务" if self.server.paused else "暂停服务", "重启服务", "退出题栈"]
            for i, item in zip((1, 2, 3, 4, 5, 0, 6, 7, 8), items):
                gui.AppendMenu(menu, c.MF_STRING if item else c.MF_SEPARATOR, i, item)
            x, y = gui.GetCursorPos()
            gui.SetForegroundWindow(self.window)
            gui.TrackPopupMenu(menu, c.TPM_RIGHTBUTTON, x, y, 0, self.window, None)
            gui.PostMessage(self.window, c.WM_NULL, 0, 0)
        finally:
            gui.DestroyMenu(menu)

    def dispatch(self, hwnd, msg, wparam, lparam):
        if msg == NOTIFY:
            if lparam == c.WM_RBUTTONUP:
                self.menu()
            elif lparam == c.WM_LBUTTONDBLCLK:
                webbrowser.open(self.url)
        elif msg == c.WM_COMMAND:
            cmd = wparam & 0xffff
            if 1 <= cmd <= 5:
                webbrowser.open(self.url + "#" + ["home", "settings", "dashboard", "bank", "costs"][cmd-1])
            elif cmd in (6, 7, 8):
                self.loop.call_soon_threadsafe(self.server.control, {6:"toggle", 7:"restart", 8:"stop"}[cmd])
        elif msg == self.recreated:
            self.update(gui.NIM_ADD)
        elif msg == REFRESH:
            self.update(gui.NIM_MODIFY)
        elif msg == c.WM_DESTROY:
            gui.Shell_NotifyIcon(gui.NIM_DELETE, (hwnd, 1))
            gui.PostQuitMessage(0)
        else:
            return gui.DefWindowProc(hwnd, msg, wparam, lparam)
        return 0

    def run(self):
        wc = gui.WNDCLASS()
        wc.hInstance = gui.GetModuleHandle(None)
        wc.lpszClassName = f"TiZhanTray{id(self)}"
        wc.lpfnWndProc = self.dispatch
        self.recreated = gui.RegisterWindowMessage("TaskbarCreated")
        self.icon = stack_icon()
        try:
            atom = gui.RegisterClass(wc)
            self.window = gui.CreateWindow(atom, "题栈", 0, 0, 0, 0, 0, 0, 0, wc.hInstance, None)
            self.update(gui.NIM_ADD)
            self.started.set()
            gui.PumpMessages()
        except Exception:
            logging.exception("Windows 托盘初始化失败")
        finally:
            self.started.set()
            if self.window and gui.IsWindow(self.window):
                gui.DestroyWindow(self.window)
            self.window = None
            if self.icon:
                gui.DestroyIcon(self.icon)
            gui.UnregisterClass(wc.lpszClassName, wc.hInstance)
