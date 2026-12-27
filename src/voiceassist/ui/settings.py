"""Settings: built automatically from the list in core/settings.py."""

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from voiceassist.core.settings import SETTINGS, Setting, SettingError
from voiceassist.runtime import apply_outside
from voiceassist.storage.database import Database
from voiceassist.ui.downloads import GpuPanel, LanguagePanel
from voiceassist.ui.engine import Engine
from voiceassist.ui.microphones import MicrophonePanel
from voiceassist.ui.voices import VoicesPanel
from voiceassist.ui.widgets import ComboBox, NoScroll, Page, button, label, restyle


class SettingsPage(Page):
    def __init__(self, database: Database, engine: Engine, on_change: Callable[[], None]) -> None:
        super().__init__("Settings")
        self._database = database
        self._on_change = on_change
        self.fields: dict[str, QWidget] = {}
        self.voices = VoicesPanel(database, engine, on_change)
        self.gpu = GpuPanel()
        self.language = LanguagePanel()
        self.microphone = MicrophonePanel(database, engine)
        self._panels = {
            "Voice recognition": self.voices,
            "Free wording": self.language,
            "GPU acceleration": self.gpu,
        }

        content = QWidget()
        content.setObjectName("scrollBody")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 16, 0)
        groups: dict[str, QFormLayout] = {}
        for setting in SETTINGS:
            if setting.hidden:
                continue
            if setting.group not in groups:
                layout.addWidget(label(setting.group, "section"))
                groups[setting.group] = form = QFormLayout()
                form.setSpacing(10)
                form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
                layout.addLayout(form)
                if setting.group in self._panels:
                    layout.addWidget(self._panels[setting.group])
            self._add_field(groups[setting.group], setting)
        layout.addStretch()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(content)
        self.body.addWidget(scroll, stretch=1)

        self.message = label(name="muted")
        self.body.addWidget(self.message)
        row = QHBoxLayout()
        row.addWidget(button("Save settings", self.save, "primary"))
        row.addWidget(button("Restore defaults", self._show_defaults))
        row.addStretch()
        self.body.addLayout(row)
        self.refresh()

    def _add_field(self, form: QFormLayout, setting: Setting) -> None:
        is_microphone = setting.key == "audio.microphone"
        field = self.microphone.box if is_microphone else _make_field(setting)
        field.setAccessibleName(setting.label)
        self.fields[setting.key] = field
        note = setting.help
        if setting.needs_restart:
            note = f"{note} Applies the next time you start listening.".strip()
        box = QVBoxLayout()
        box.setSpacing(3)
        box.addWidget(field)
        if is_microphone:
            box.addWidget(self.microphone)
        if note:
            box.addWidget(label(note, "muted"))
        name = label(setting.label, wrap=True)
        name.setFixedWidth(190)
        form.addRow(name, box)

    def refresh(self) -> None:
        self._show_values(self._database.all_settings())
        self._refresh_panels()
        self._say("")

    def _refresh_panels(self) -> None:
        for panel in self._panels.values():
            panel.refresh()

    def _show_values(self, values: dict[str, Any]) -> None:
        for key, field in self.fields.items():
            _write(field, values[key])

    def _show_defaults(self) -> None:
        self._show_values({s.key: s.default for s in SETTINGS})
        self._say("Defaults are filled in. Press Save settings to keep them.")

    def save(self) -> None:
        try:
            self._database.set_many({key: _read(field) for key, field in self.fields.items()})
        except SettingError as error:
            self._say(f"Not saved: {error}", "error")
            return
        self._refresh_panels()
        try:
            apply_outside(self._database)
        except OSError as error:
            self._say(f"Saved, but starting with the computer can't be changed: {error}", "error")
        else:
            self._say("Settings saved.")
        self._on_change()

    def _say(self, text: str, name: str = "muted") -> None:
        restyle(self.message, name)
        self.message.setText(text)


class _SpinBox(NoScroll, QSpinBox):
    pass


class _DoubleSpinBox(NoScroll, QDoubleSpinBox):
    pass


def _make_field(setting: Setting) -> QWidget:
    if setting.choices:
        box = ComboBox()
        for value, name in zip(setting.choices, setting.names or setting.choices, strict=True):
            box.addItem(name, value)
        return box
    if isinstance(setting.default, bool):
        return QCheckBox()
    if isinstance(setting.default, int | float):
        spin = _SpinBox() if isinstance(setting.default, int) else _DoubleSpinBox()
        spin.setRange(setting.minimum, setting.maximum)
        if isinstance(spin, QDoubleSpinBox):
            spin.setSingleStep(0.05)
        elif setting.maximum > 100:
            spin.setSingleStep(50)
        return spin
    return QLineEdit()


def _read(field: QWidget) -> Any:
    if isinstance(field, QCheckBox):
        return field.isChecked()
    if isinstance(field, ComboBox):
        return field.currentData()
    if isinstance(field, QLineEdit):
        return field.text()
    if isinstance(field, QDoubleSpinBox):
        return round(field.value(), 2)
    return field.value()


def _write(field: QWidget, value: Any) -> None:
    if isinstance(field, QCheckBox):
        field.setChecked(value)
    elif isinstance(field, ComboBox):
        field.choose(value, "System default" if value == "" else "The saved one")
    elif isinstance(field, QLineEdit):
        field.setText(value)
    else:
        field.setValue(value)
