from __future__ import annotations

from textual.app import ComposeResult
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Label, ListItem, ListView

from .models import CameraState, Resolution


def resolution_options(cam: CameraState) -> list[tuple[str, Resolution | None]]:
    options: list[tuple[str, Resolution | None]] = [("Default (camera native)", None)]
    for mode in cam.supported_modes:
        options.append((str(mode), mode))
    return options


class ResolutionScreen(ModalScreen[tuple[bool, Resolution | None]]):
    """Modal to pick a resolution. Dismisses with (changed, resolution)."""

    BINDINGS = [("escape", "cancel", "Cancel")]

    def __init__(self, cam: CameraState) -> None:
        super().__init__()
        self._options = resolution_options(cam)
        self._camera_name = cam.name

    def compose(self) -> ComposeResult:
        with Vertical(id="settings-box"):
            yield Label(f"Resolution — {self._camera_name}")
            yield ListView(
                *[ListItem(Label(label), id=f"opt-{i}") for i, (label, _) in enumerate(self._options)]
            )

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        index = int(event.item.id.removeprefix("opt-"))
        _, resolution = self._options[index]
        self.dismiss((True, resolution))

    def action_cancel(self) -> None:
        self.dismiss((False, None))
