from __future__ import annotations

from pathlib import Path

from textual.app import App, ComposeResult
from textual.widgets import DataTable, Footer, Header, Static

from .backends import select_backend
from .backends.base import CaptureBackend
from .manager import RecordingManager
from .models import RecordingStatus, Resolution
from .monitor import DeviceMonitor
from .settings_screen import ResolutionScreen
from .settings_store import default_settings_path, load_resolutions, save_resolution

_STATUS_LABEL = {
    RecordingStatus.IDLE: "idle",
    RecordingStatus.RECORDING: "● REC",
    RecordingStatus.ERROR: "error",
    RecordingStatus.DISCONNECTED: "disconnected",
}

_PERMISSION_HINTS = (
    "permission", "not authorized", "denied",
    "operation not permitted", "abort() called", "tcc",
)


def looks_like_permission_error(text: str) -> bool:
    low = text.lower()
    return any(hint in low for hint in _PERMISSION_HINTS)


def status_label(cam) -> str:
    """Status text for a camera row: 'disabled' overrides the recording status."""
    if not cam.enabled:
        return "disabled"
    return _STATUS_LABEL[cam.status]


class MultitrackApp(App):
    TITLE = "Multitrack Video Recorder"

    CSS = """
    #status { height: 1; color: $text-muted; }
    #settings-box { width: 50; height: auto; background: $panel; border: solid $accent; padding: 1; }
    """

    BINDINGS = [
        ("s", "start", "Start"),
        ("x", "stop", "Stop"),
        ("a", "start_all", "Start all"),
        ("X", "stop_all", "Stop all"),
        ("d", "toggle_enabled", "Enable/Disable"),
        ("c", "settings", "Resolution"),
        ("q", "quit_app", "Quit"),
    ]

    def __init__(self, output_dir: Path, backend: CaptureBackend | None = None) -> None:
        super().__init__()
        self._backend = backend or select_backend()
        self._output_dir = Path(output_dir)
        # Overridable by tests before mount:
        self.manager_ffmpeg_bin: list[str] | str = "ffmpeg"
        self.watchdog_interval: float = 1.0
        self.watchdog_grace: float = 8.0
        self.settings_path: Path | None = None
        self.manager: RecordingManager | None = None
        self.monitor: DeviceMonitor | None = None
        self.selected_camera: str | None = None
        self._saved_resolutions: dict[str, Resolution] = {}

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        table = DataTable(id="cameras", cursor_type="row")
        table.add_columns("Camera", "Status", "Elapsed", "Resolution", "File")
        yield table
        yield Static("", id="status")
        yield Footer()

    def on_mount(self) -> None:
        self._settings_path = self.settings_path or default_settings_path()
        self._saved_resolutions = load_resolutions(self._settings_path)
        self.manager = RecordingManager(
            self._backend, self._output_dir, ffmpeg_bin=self.manager_ffmpeg_bin
        )
        self.monitor = DeviceMonitor(
            self._backend,
            on_added=self._on_camera_added,
            on_removed=self._on_camera_removed,
            interval=2.0,
        )
        self.run_worker(self.monitor.run(), exclusive=False, name="monitor")
        self.run_worker(
            self.manager.run_watchdog(
                interval=self.watchdog_interval, grace=self.watchdog_grace
            ),
            exclusive=False,
            name="watchdog",
        )
        self.set_interval(0.5, self._refresh_table)
        self.query_one("#cameras", DataTable).focus()

    # -- monitor callbacks ----------------------------------------------------

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        if event.row_key is not None and event.row_key.value is not None:
            self.selected_camera = event.row_key.value

    def _on_camera_added(self, name: str) -> None:
        self.manager.add_camera(name)
        saved = self._saved_resolutions.get(name)
        if saved is not None:
            self.manager.cameras[name].resolution = saved
        if self.selected_camera is None:
            self.selected_camera = name
        self._refresh_table()
        self._set_status(f"Connected: {name}")

    def _apply_resolution(self, name: str, resolution: Resolution | None) -> None:
        """Set a camera's resolution and persist the choice across launches."""
        cam = self.manager.cameras.get(name)
        if cam is None:
            return
        cam.resolution = resolution
        if resolution is None:
            self._saved_resolutions.pop(name, None)
        else:
            self._saved_resolutions[name] = resolution
        save_resolution(self._settings_path, name, resolution)

    def _on_camera_removed(self, name: str) -> None:
        self.manager.remove_camera(name)
        self._refresh_table()
        self._set_status(f"Disconnected: {name}")

    # -- rendering ------------------------------------------------------------

    def _refresh_table(self) -> None:
        table = self.query_one("#cameras", DataTable)
        table.clear()
        cameras = self.manager.cameras
        self._update_hint(cameras)
        for name, cam in cameras.items():
            elapsed_s = self.manager.elapsed(name)
            elapsed = f"{elapsed_s:.0f}s" if elapsed_s is not None else "-"
            resolution = str(cam.resolution) if cam.resolution else "default"
            file_cell = Path(cam.last_output).name if cam.last_output else "-"
            table.add_row(
                name, status_label(cam), elapsed, resolution, file_cell, key=name
            )
        self._restore_cursor(table)

    def _restore_cursor(self, table: DataTable) -> None:
        name = self.selected_camera
        if name is not None and name in self.manager.cameras:
            try:
                table.move_cursor(row=table.get_row_index(name))
            except Exception:
                pass

    def _update_hint(self, cameras) -> None:
        # Only override the status line for empty/error states; otherwise leave
        # connect/disconnect messages in place.
        if not cameras:
            self._set_status(
                "No cameras detected. If this persists, grant Camera & Microphone "
                "access in System Settings → Privacy & Security, then relaunch."
            )
            return
        for name, cam in cameras.items():
            if cam.status is RecordingStatus.ERROR and cam.last_error:
                if looks_like_permission_error(cam.last_error):
                    self._set_status(
                        f"{name}: camera/microphone access denied — grant it in "
                        "System Settings → Privacy & Security, then retry."
                    )
                else:
                    last_line = cam.last_error.splitlines()[-1][:80]
                    self._set_status(f"{name}: recording error — {last_line}")
                return

    def _set_status(self, message: str) -> None:
        self.query_one("#status", Static).update(message)

    def _current_camera(self) -> str | None:
        name = self.selected_camera
        if name is not None and name in self.manager.cameras:
            return name
        cameras = list(self.manager.cameras)
        return cameras[0] if cameras else None

    # -- actions --------------------------------------------------------------

    async def action_start(self) -> None:
        name = self._current_camera()
        if name:
            await self.manager.start_camera(name)

    async def action_stop(self) -> None:
        name = self._current_camera()
        if name:
            await self.manager.stop_camera(name)

    async def action_start_all(self) -> None:
        await self.manager.start_all()

    async def action_stop_all(self) -> None:
        await self.manager.stop_all()

    def action_toggle_enabled(self) -> None:
        name = self._current_camera()
        if name:
            self.manager.toggle_enabled(name)

    async def action_settings(self) -> None:
        name = self._current_camera()
        if not name:
            return
        await self.manager.load_modes(name)
        cam = self.manager.cameras[name]

        def _apply(result) -> None:
            changed, resolution = result
            if changed:
                self._apply_resolution(name, resolution)

        await self.push_screen(ResolutionScreen(cam), _apply)

    async def action_quit_app(self) -> None:
        if self.monitor:
            self.monitor.stop()
        if self.manager:
            self.manager.stop_watchdog()
            await self.manager.stop_all()
        self.exit()
