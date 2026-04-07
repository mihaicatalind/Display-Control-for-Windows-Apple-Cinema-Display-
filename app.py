import argparse
import ctypes
import tkinter as tk
from tkinter import ttk
from dataclasses import dataclass
from tkinter import messagebox

try:
    from pycaw.pycaw import AudioUtilities
except Exception:
    AudioUtilities = None


class PHYSICAL_MONITOR(ctypes.Structure):
    _fields_ = [
        ("hPhysicalMonitor", ctypes.c_void_p),
        ("szPhysicalMonitorDescription", ctypes.c_wchar * 128),
    ]


@dataclass
class MonitorInfo:
    index: int
    name: str
    min_value: int
    current_value: int
    max_value: int


class Dxva2Brightness:
    def __init__(self, monitor_index: int | None = None, name_contains: str | None = None):
        self.monitor_index = monitor_index
        self.name_contains = name_contains.lower() if name_contains else None
        self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        self.dxva2 = ctypes.WinDLL("dxva2", use_last_error=True)

    def _enum_physical_monitors(self) -> list[PHYSICAL_MONITOR]:
        hmonitors: list[int] = []

        enum_proc_type = ctypes.WINFUNCTYPE(
            ctypes.c_int,
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_long * 4),
            ctypes.c_long,
        )

        def _callback(hmonitor, _hdc, _lprc, _lparam):
            hmonitors.append(int(hmonitor))
            return 1

        enum_proc = enum_proc_type(_callback)
        self.user32.EnumDisplayMonitors(None, None, enum_proc, 0)

        physical: list[PHYSICAL_MONITOR] = []
        for hmonitor in hmonitors:
            count = ctypes.c_ulong(0)
            ok = self.dxva2.GetNumberOfPhysicalMonitorsFromHMONITOR(
                ctypes.c_void_p(hmonitor), ctypes.byref(count)
            )
            if not ok or count.value == 0:
                continue

            arr = (PHYSICAL_MONITOR * count.value)()
            ok = self.dxva2.GetPhysicalMonitorsFromHMONITOR(ctypes.c_void_p(hmonitor), count.value, arr)
            if not ok:
                continue

            for i in range(count.value):
                physical.append(arr[i])

        return physical

    def _destroy_monitors(self, monitors: list[PHYSICAL_MONITOR]) -> None:
        for monitor in monitors:
            if monitor.hPhysicalMonitor:
                self.dxva2.DestroyPhysicalMonitor(monitor.hPhysicalMonitor)

    def _read_triplet(self, handle: ctypes.c_void_p) -> tuple[int, int, int]:
        mn = ctypes.c_ulong(0)
        cur = ctypes.c_ulong(0)
        mx = ctypes.c_ulong(0)
        ok = self.dxva2.GetMonitorBrightness(handle, ctypes.byref(mn), ctypes.byref(cur), ctypes.byref(mx))
        if not ok:
            raise RuntimeError("GetMonitorBrightness failed.")
        return int(mn.value), int(cur.value), int(mx.value)

    def list_monitors(self) -> list[MonitorInfo]:
        monitors = self._enum_physical_monitors()
        if not monitors:
            return []

        rows: list[MonitorInfo] = []
        try:
            for i, monitor in enumerate(monitors):
                try:
                    mn, cur, mx = self._read_triplet(monitor.hPhysicalMonitor)
                    rows.append(
                        MonitorInfo(
                            index=i,
                            name=str(monitor.szPhysicalMonitorDescription),
                            min_value=mn,
                            current_value=cur,
                            max_value=mx,
                        )
                    )
                except Exception:
                    continue
            return rows
        finally:
            self._destroy_monitors(monitors)

    def _select_index(self, infos: list[MonitorInfo]) -> int:
        if not infos:
            raise RuntimeError("No DXVA2 brightness-compatible monitor found.")

        if self.monitor_index is not None:
            if self.monitor_index < 0 or self.monitor_index >= len(infos):
                raise RuntimeError(f"Monitor index {self.monitor_index} is out of range.")
            return self.monitor_index

        if self.name_contains:
            for info in infos:
                if self.name_contains in info.name.lower():
                    return info.index

        for info in infos:
            low = info.name.lower()
            if "apple" in low or "cinema" in low or "studio" in low:
                return info.index

        return infos[0].index

    def _get_selected_info(self, infos: list[MonitorInfo]) -> MonitorInfo:
        idx = self._select_index(infos)
        for info in infos:
            if info.index == idx:
                return info
        raise RuntimeError("Selected monitor not found.")

    def get_percent(self) -> int:
        infos = self.list_monitors()
        info = self._get_selected_info(infos)
        span = info.max_value - info.min_value
        if span <= 0:
            return 0
        return round(((info.current_value - info.min_value) / span) * 100)

    def set_percent(self, percent: int) -> None:
        monitors = self._enum_physical_monitors()
        if not monitors:
            raise RuntimeError("No DXVA2 brightness-compatible monitor found.")

        try:
            infos = []
            for i, monitor in enumerate(monitors):
                try:
                    mn, cur, mx = self._read_triplet(monitor.hPhysicalMonitor)
                    infos.append(MonitorInfo(i, str(monitor.szPhysicalMonitorDescription), mn, cur, mx))
                except Exception:
                    continue

            info = self._get_selected_info(infos)
            handle = monitors[info.index].hPhysicalMonitor
            p = max(0, min(100, int(percent)))
            span = info.max_value - info.min_value
            target = info.min_value + round((p / 100) * span)
            ok = self.dxva2.SetMonitorBrightness(handle, ctypes.c_ulong(target))
            if not ok:
                raise RuntimeError("SetMonitorBrightness failed.")
        finally:
            self._destroy_monitors(monitors)

    def force_max(self) -> None:
        self.set_percent(100)


class WindowsVolumeController:
    def __init__(self):
        if AudioUtilities is None:
            raise RuntimeError("pycaw is not installed. Run: python -m pip install -r requirements.txt")
        self.device = self._pick_output_device()
        self.endpoint = self.device.EndpointVolume
        self.device_name = getattr(self.device, "FriendlyName", "Unknown Output")

    @staticmethod
    def _pick_output_device():
        devices = AudioUtilities.GetAllDevices()
        active_render = []
        for dev in devices:
            dev_id = str(getattr(dev, "id", "")).lower()
            state = str(getattr(dev, "state", "")).lower()
            if dev_id.startswith("{0.0.0.") and "active" in state:
                active_render.append(dev)

        if not active_render:
            return AudioUtilities.GetSpeakers()

        for dev in active_render:
            name = str(getattr(dev, "FriendlyName", "")).lower()
            if any(k in name for k in ("apple", "cinema", "display", "studio")):
                return dev

        return AudioUtilities.GetSpeakers()

    def get_percent(self) -> int:
        scalar = float(self.endpoint.GetMasterVolumeLevelScalar())
        return max(0, min(100, round(scalar * 100)))

    def set_percent(self, percent: int) -> None:
        p = max(0, min(100, int(percent))) / 100.0
        self.endpoint.SetMasterVolumeLevelScalar(p, None)
        self.endpoint.SetMute(0, None)


class Controller:
    def __init__(self, monitor_index: int | None = None, name_contains: str | None = None):
        self.brightness = Dxva2Brightness(monitor_index=monitor_index, name_contains=name_contains)
        self.volume = WindowsVolumeController()

    def get_brightness(self) -> int:
        return self.brightness.get_percent()

    def set_brightness(self, percent: int) -> None:
        self.brightness.set_percent(percent)

    def force_max_brightness(self) -> None:
        self.brightness.force_max()

    def get_volume(self) -> int:
        return self.volume.get_percent()

    def set_volume(self, percent: int) -> None:
        self.volume.set_percent(percent)

    def volume_backend_name(self) -> str:
        return f"Audio: {self.volume.device_name}"


class App:
    BG = "#0B0B0D"
    SURFACE = "#16161A"
    SURFACE_2 = "#2E2E33"
    TEXT = "#F5F5F7"
    SUBTEXT = "#8E8E93"
    ACCENT = "#2997FF"

    def __init__(self, controller: Controller):
        self.controller = controller
        self.root = tk.Tk()
        self.root.title("Display Control")
        self.root.geometry("520x330")
        self.root.resizable(False, False)
        self.root.configure(bg=self.BG)

        self.status_var = tk.StringVar(value="Ready")
        self.brightness_var = tk.IntVar(value=50)
        self.volume_var = tk.IntVar(value=50)

        self._brightness_job = None
        self._volume_job = None
        self._suspend_callbacks = False

        self._build_ui()

    def _build_ui(self):
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure(
            "Apple.Horizontal.TScale",
            background=self.SURFACE,
            troughcolor="#6B6B70",
            bordercolor="#6B6B70",
            darkcolor="#FFFFFF",
            lightcolor="#FFFFFF",
        )

        outer = tk.Frame(self.root, bg=self.BG, padx=18, pady=16)
        outer.pack(fill="both", expand=True)

        header = tk.Frame(outer, bg=self.BG)
        header.pack(fill="x")
        tk.Label(
            header,
            text="Display Control",
            bg=self.BG,
            fg=self.TEXT,
            font=("SF Pro Display", 20, "bold"),
        ).pack(anchor="w")
        tk.Label(
            header,
            text="Minimal monitor + audio control",
            bg=self.BG,
            fg=self.SUBTEXT,
            font=("SF Pro Display", 10),
        ).pack(anchor="w", pady=(2, 10))

        card = tk.Frame(outer, bg=self.SURFACE, bd=0, highlightthickness=1, highlightbackground="#2A2A2E")
        card.pack(fill="both", expand=True)

        content = tk.Frame(card, bg=self.SURFACE, padx=14, pady=14)
        content.pack(fill="both", expand=True)

        self._add_slider_row(content, "Brightness", self.brightness_var, self._on_brightness_drag)
        self._add_slider_row(content, "Volume", self.volume_var, self._on_volume_drag, pady_top=10)

        buttons = tk.Frame(content, bg=self.SURFACE)
        buttons.pack(fill="x", pady=(14, 4))

        tk.Button(
            buttons,
            text="Refresh",
            command=self.load_current_values,
            bg=self.SURFACE_2,
            fg=self.TEXT,
            activebackground="#2D2D32",
            activeforeground=self.TEXT,
            relief="flat",
            bd=0,
            padx=14,
            pady=7,
            font=("SF Pro Display", 10),
        ).pack(side="left")

        tk.Button(
            buttons,
            text="Force Max Brightness",
            command=self.force_max_brightness,
            bg=self.ACCENT,
            fg="#FFFFFF",
            activebackground="#4AA8FF",
            activeforeground="#FFFFFF",
            relief="flat",
            bd=0,
            padx=14,
            pady=7,
            font=("SF Pro Display", 10, "bold"),
        ).pack(side="left", padx=(8, 0))

        self.backend_var = tk.StringVar(value=self.controller.volume_backend_name())
        tk.Label(
            content,
            textvariable=self.backend_var,
            bg=self.SURFACE,
            fg=self.SUBTEXT,
            font=("SF Pro Display", 9),
        ).pack(anchor="w", pady=(10, 0))

        tk.Label(
            content,
            textvariable=self.status_var,
            bg=self.SURFACE,
            fg=self.SUBTEXT,
            font=("SF Pro Display", 9),
        ).pack(anchor="w", pady=(2, 0))

    def _add_slider_row(self, parent, label, variable, callback, pady_top=0):
        row = tk.Frame(parent, bg=self.SURFACE)
        row.pack(fill="x", pady=(pady_top, 0))

        top = tk.Frame(row, bg=self.SURFACE)
        top.pack(fill="x")
        tk.Label(
            top,
            text=label,
            bg=self.SURFACE,
            fg=self.TEXT,
            font=("SF Pro Display", 11, "bold"),
        ).pack(side="left")
        tk.Label(
            top,
            textvariable=variable,
            bg=self.SURFACE,
            fg=self.SUBTEXT,
            font=("SF Pro Display", 10),
        ).pack(side="right")

        scale = ttk.Scale(
            row,
            from_=0,
            to=100,
            orient="horizontal",
            command=callback,
            variable=variable,
            length=470,
            style="Apple.Horizontal.TScale",
        )
        scale.pack(fill="x", pady=(5, 0))

    def _on_brightness_drag(self, _value: str):
        if self._suspend_callbacks:
            return
        if self._brightness_job is not None:
            self.root.after_cancel(self._brightness_job)
        value = self.brightness_var.get()
        self._brightness_job = self.root.after(100, lambda: self._set_brightness(value))

    def _on_volume_drag(self, _value: str):
        if self._suspend_callbacks:
            return
        if self._volume_job is not None:
            self.root.after_cancel(self._volume_job)
        value = self.volume_var.get()
        self._volume_job = self.root.after(100, lambda: self._set_volume(value))

    def _set_brightness(self, value: int):
        try:
            self.controller.set_brightness(value)
            self.status_var.set(f"Brightness {value}%")
        except Exception as exc:
            self.status_var.set("Brightness error")
            messagebox.showerror("Brightness error", str(exc))

    def _set_volume(self, value: int):
        try:
            self.controller.set_volume(value)
            self.status_var.set(f"Volume {value}%")
        except Exception as exc:
            self.status_var.set("Volume error")
            messagebox.showerror("Volume error", str(exc))

    def load_current_values(self):
        self._suspend_callbacks = True
        try:
            self.brightness_var.set(self.controller.get_brightness())
            self.volume_var.set(self.controller.get_volume())
            self.backend_var.set(self.controller.volume_backend_name())
            self.status_var.set("Synced from system")
        except Exception as exc:
            self.status_var.set("Refresh failed")
            messagebox.showerror("Refresh error", str(exc))
        finally:
            self._suspend_callbacks = False

    def force_max_brightness(self):
        try:
            self.controller.force_max_brightness()
            self.brightness_var.set(100)
            self.status_var.set("Forced max brightness")
        except Exception as exc:
            self.status_var.set("Force max failed")
            messagebox.showerror("Brightness error", str(exc))

    def run(self):
        self.load_current_values()
        self.root.mainloop()


def print_diagnostics(monitor_index: int | None, name_contains: str | None) -> None:
    bright = Dxva2Brightness(monitor_index=monitor_index, name_contains=name_contains)
    rows = bright.list_monitors()
    if rows:
        print("DXVA2 monitors:")
        for row in rows:
            print(
                f"[{row.index}] {row.name} | range {row.min_value}-{row.max_value} | current {row.current_value}"
            )
    else:
        print("No DXVA2 brightness-compatible monitor found.")

    if AudioUtilities is None:
        print("\nAudio backend: pycaw not installed")
        return

    try:
        vol = WindowsVolumeController()
        print(f"\nAudio backend: {vol.device_name} | current {vol.get_percent()}%")
    except Exception as exc:
        print(f"\nAudio backend error: {exc}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Windows monitor brightness + volume controller")
    parser.add_argument("--list", action="store_true", help="List monitor/audio diagnostics and exit")
    parser.add_argument("--index", type=int, help="DXVA2 monitor index")
    parser.add_argument("--name", type=str, help="Monitor name filter")
    args = parser.parse_args()

    if args.list:
        print_diagnostics(args.index, args.name)
        return

    app = App(Controller(monitor_index=args.index, name_contains=args.name))
    app.run()


if __name__ == "__main__":
    main()
