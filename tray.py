"""The small icon by the clock. Left-click opens the app; right-click shows a menu."""
import ctypes
import threading
from ctypes import wintypes as w

user32 = ctypes.WinDLL("user32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
CLICKED, OPEN, QUIT, ADD = 0x8001, 1, 2, 3
WM_DESTROY, WM_CLOSE, WM_COMMAND = 0x0002, 0x0010, 0x0111
LEFT_UP, RIGHT_UP = 0x0202, 0x0205


class WNDCLASS(ctypes.Structure):
    _fields_ = [("style", w.UINT), ("proc", WNDPROC), ("clsExtra", ctypes.c_int),
                ("wndExtra", ctypes.c_int), ("instance", w.HINSTANCE), ("icon", w.HICON),
                ("cursor", w.HANDLE), ("brush", w.HBRUSH), ("menu", w.LPCWSTR), ("name", w.LPCWSTR)]


class NOTIFYICONDATA(ctypes.Structure):
    _fields_ = [("size", w.DWORD), ("hwnd", w.HWND), ("id", w.UINT), ("flags", w.UINT),
                ("message", w.UINT), ("icon", w.HICON), ("tip", w.WCHAR * 128), ("state", w.DWORD),
                ("stateMask", w.DWORD), ("info", w.WCHAR * 256), ("version", w.UINT),
                ("infoTitle", w.WCHAR * 64), ("infoFlags", w.DWORD), ("guid", ctypes.c_byte * 16),
                ("balloonIcon", w.HICON)]


def declare(fn, result, *args):
    fn.restype, fn.argtypes = result, args


declare(kernel32.GetModuleHandleW, w.HMODULE, w.LPCWSTR)
declare(user32.DefWindowProcW, LRESULT, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
declare(user32.RegisterClassW, w.ATOM, ctypes.POINTER(WNDCLASS))
declare(user32.CreateWindowExW, w.HWND, w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, ctypes.c_int, ctypes.c_int,
        ctypes.c_int, ctypes.c_int, w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID)
declare(user32.LoadImageW, w.HANDLE, w.HINSTANCE, w.LPCWSTR, w.UINT, ctypes.c_int, ctypes.c_int, w.UINT)
declare(user32.PostMessageW, w.BOOL, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
declare(user32.GetMessageW, ctypes.c_int, ctypes.POINTER(w.MSG), w.HWND, w.UINT, w.UINT)
declare(user32.DispatchMessageW, LRESULT, ctypes.POINTER(w.MSG))
declare(user32.CreatePopupMenu, w.HMENU)
declare(user32.AppendMenuW, w.BOOL, w.HMENU, w.UINT, ctypes.c_size_t, w.LPCWSTR)
declare(user32.TrackPopupMenu, w.BOOL, w.HMENU, w.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.HWND, w.LPVOID)
declare(user32.DestroyMenu, w.BOOL, w.HMENU)
declare(user32.DestroyWindow, w.BOOL, w.HWND)
declare(user32.SetForegroundWindow, w.BOOL, w.HWND)
declare(user32.GetCursorPos, w.BOOL, ctypes.POINTER(w.POINT))
declare(shell32.Shell_NotifyIconW, w.BOOL, w.DWORD, ctypes.POINTER(NOTIFYICONDATA))


class Tray:
    """Runs on its own thread. Calls on_open, on_quit or on_add from that thread."""

    def __init__(self, icon_file, on_open, on_quit, on_add):
        self.icon_file = icon_file
        self.actions = {OPEN: on_open, QUIT: on_quit, ADD: on_add}
        self.hwnd, self.working = None, False
        self.ready = threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()
        self.ready.wait(5)

    def run(self):
        try:
            self.proc = WNDPROC(self.handle)  # kept, or Windows would call freed memory
            here = kernel32.GetModuleHandleW(None)
            cls = WNDCLASS(proc=self.proc, instance=here, name="MyAssistantTray")
            user32.RegisterClassW(ctypes.byref(cls))
            self.restarted = user32.RegisterWindowMessageW("TaskbarCreated")
            self.hwnd = user32.CreateWindowExW(0, cls.name, "My Assistant tray", 0, 0, 0, 0, 0, None, None, here, None)
            size = user32.GetSystemMetrics(49)
            icon = user32.LoadImageW(None, self.icon_file, 1, size, size, 0x10)
            self.data = NOTIFYICONDATA(size=ctypes.sizeof(NOTIFYICONDATA), hwnd=self.hwnd, id=1,
                                       flags=7, message=CLICKED, icon=icon, tip="My Assistant")
            self.working = bool(self.hwnd and icon and shell32.Shell_NotifyIconW(0, ctypes.byref(self.data)))
        finally:
            self.ready.set()
        msg = w.MSG()
        while self.hwnd and user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.DispatchMessageW(ctypes.byref(msg))

    def handle(self, hwnd, message, wparam, lparam):
        if message == CLICKED and lparam == LEFT_UP:
            self.actions[OPEN]()
        elif message == CLICKED and lparam == RIGHT_UP:
            self.menu(hwnd)
        elif message == WM_COMMAND:
            self.actions.get(wparam & 0xFFFF, self.actions[OPEN])()
        elif message == WM_CLOSE:
            shell32.Shell_NotifyIconW(2, ctypes.byref(self.data))
            user32.DestroyWindow(hwnd)
        elif message == WM_DESTROY:
            user32.PostQuitMessage(0)
        elif self.working and message == self.restarted:  # Windows redrew the taskbar
            shell32.Shell_NotifyIconW(0, ctypes.byref(self.data))
        else:
            return user32.DefWindowProcW(hwnd, message, wparam, lparam)
        return 0

    def menu(self, hwnd):
        menu, at = user32.CreatePopupMenu(), w.POINT()
        user32.AppendMenuW(menu, 0, ADD, "Add a task")
        user32.AppendMenuW(menu, 0, OPEN, "Open My Assistant")
        user32.AppendMenuW(menu, 0, QUIT, "Quit (stops reminders)")
        user32.GetCursorPos(ctypes.byref(at))
        user32.SetForegroundWindow(hwnd)  # so clicking elsewhere closes the menu
        user32.TrackPopupMenu(menu, 0x20, at.x, at.y, 0, hwnd, None)
        user32.DestroyMenu(menu)

    def stop(self):
        if self.hwnd:
            user32.PostMessageW(self.hwnd, WM_CLOSE, 0, 0)
            self.thread.join(2)
