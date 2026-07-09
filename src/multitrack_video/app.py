from __future__ import annotations

from pathlib import Path

from textual.app import App, ComposeResult
from textual.widgets import DataTable, Footer, Header, Static

from .backends import select_backend
from .backends.base import CaptureBackend
from .manager import RecordingManager
from .models import RecordingStatus
from .monitor import DeviceMonitor
from .settings_screen import ResolutionScreen

_STATUS_LABEL = {
    RecordingStatus.IDLE: "idle",
    RecordingStatus.RECORDING: "● REC",
    RecordingStatus.ERROR: "error",
    RecordingStatus.DISCONNECTED: "disconnected",
}


class MultitrackApp(App):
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
        self.manager: RecordingManager | None = None
        self.monitor: DeviceMonitor | None = None
        self.selected_camera: str | None = None

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        table = DataTable(id="cameras", cursor_type="row")
        table.add_columns("Camera", "Status", "Elapsed", "Resolution", "File")
        yield table
        yield Static("", id="status")
        yield Footer()

    def on_mount(self) -> None:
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
        self.set_interval(0.5, self._refresh_table)

    # -- monitor callbacks ----------------------------------------------------

    def _on_camera_added(self, name: str) -> None:
        self.manager.add_camera(name)
        if self.selected_camera is None:
            self.selected_camera = name
        self._set_status(f"Connected: {name}")

    def _on_camera_removed(self, name: str) -> None:
        self.manager.remove_camera(name)
        self._set_status(f"Disconnected: {name}")

    # -- rendering ------------------------------------------------------------

    def _refresh_table(self) -> None:
        table = self.query_one("#cameras", DataTable)
        table.clear()
        if not self.manager.cameras:
            self._set_status(
                "No cameras detected. If this persists, grant Camera & Microphone "
                "access in System Settings → Privacy & Security, then relaunch."
            )
        for name, cam in self.manager.cameras.items():
            recorder = self.manager._recorders.get(name)
            elapsed = f"{recorder.elapsed():.0f}s" if recorder else "-"
            resolution = str(cam.resolution) if cam.resolution else "default"
            file_cell = Path(cam.last_output).name if cam.last_output else "-"
            label = _STATUS_LABEL[cam.status]
            if not cam.enabled:
                label = f"[disabled] {label}"
            table.add_row(name, label, elapsed, resolution, file_cell, key=name)

    def _set_status(self, message: str) -> None:
        self.query_one("#status", Static).update(message)

    def _current_camera(self) -> str | None:
        table = self.query_one("#cameras", DataTable)
        if table.row_count and table.cursor_row is not None:
            try:
                row_key = table.coordinate_to_cell_key((table.cursor_row, 0)).row_key
                return row_key.value
            except Exception:
                pass
        return self.selected_camera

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
                cam.resolution = resolution

        await self.push_screen(ResolutionScreen(cam), _apply)

    async def action_quit_app(self) -> None:
        if self.monitor:
            self.monitor.stop()
        if self.manager:
            await self.manager.stop_all()
        self.exit()
