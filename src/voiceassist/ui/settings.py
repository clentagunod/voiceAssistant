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
    QPlainTextEdit,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from voiceassist.core.assistant import SettingsChanged
from voiceassist.core.settings import SETTINGS, Setting, SettingError
from voiceassist.outside import apply_outside
from voiceassist.storage.database import Database
from voiceassist.ui.backup import BackupPanel
from voiceassist.ui.downloads import GpuPanel, LanguagePanel
from voiceassist.ui.engine import Engine
from voiceassist.ui.microphones import MicrophonePanel, SpeakerPanel
from voiceassist.ui.profiles import ProfilesPanel
from voiceassist.ui.voices import VoicesPanel
from voiceassist.ui.widgets import ComboBox, NoScroll, Page, button, label, restyle


class SettingsPage(Page):
    def __init__(self, database: Database, engine: Engine, on_change: Callable[..., None]) -> None:
        """`on_change` lets a running assistant follow. With True after it, some of the changes
        only count when it starts again."""
        super().__init__("Settings")
        self._database = database
        self._on_change = on_change
        self.fields: dict[str, QWidget] = {}
        self.profiles = ProfilesPanel(database, engine, self.save)
        self.profiles.used.connect(self._on_profile)
        self.profiles.changed.connect(lambda: on_change())
        self.backup = BackupPanel(database, engine)
        self.backup.restored.connect(self._on_restored)
        self.voices = VoicesPanel(database, engine, on_change)
        self.gpu = GpuPanel()
        self.language = LanguagePanel(database)
        self.replies = LanguagePanel(database, "replies.model")
        self.microphone = MicrophonePanel(
            database, engine, lambda: self.fields["audio.quiet_limit"].value()
        )
        self.speaker = SpeakerPanel(database.get)
        self._devices = {"audio.microphone": self.microphone, "audio.speaker": self.speaker}
        self._panels = {
            "Voice recognition": self.voices,
            "Free wording": self.language,
            "Qwen replies": self.replies,
            "GPU acceleration": self.gpu,
        }

        content = QWidget()
        content.setObjectName("scrollBody")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 16, 0)
        layout.addWidget(label("Profiles", "section"))
        layout.addWidget(self.profiles)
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
        reply_model = self.fields["replies.model"]
        reply_model.currentIndexChanged.connect(
            lambda: self.replies.show_model(reply_model.currentData())
        )
        self.replies.download.finished.connect(self._reply_downloaded)
        layout.addWidget(label("Backup", "section"))
        layout.addWidget(self.backup)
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
        engine.event.connect(self._follow)
        self.refresh()

    def _add_field(self, form: QFormLayout, setting: Setting) -> None:
        device = self._devices.get(setting.key)
        field = device.box if device else _make_field(setting)
        field.setAccessibleName(setting.label)
        self.fields[setting.key] = field
        note = setting.help
        if setting.needs_restart:
            note = f"{note} Applies the next time you start listening.".strip()
        box = QVBoxLayout()
        box.setSpacing(3)
        box.addWidget(field)
        if device:
            box.addWidget(device)
        if note:
            box.addWidget(label(note, "muted"))
        if isinstance(field, QPlainTextEdit) and setting.longest:
            count = label(name="muted")
            count.setAlignment(Qt.AlignmentFlag.AlignRight)

            def update_count() -> None:
                length = len(field.toPlainText().strip())
                count.setText(f"{length:,} / {setting.longest:,} characters")
                restyle(count, "error" if length > setting.longest else "muted")

            field.textChanged.connect(update_count)
            box.addWidget(count)
        name = label(setting.label, wrap=True)
        name.setFixedWidth(190)
        form.addRow(name, box)

    def refresh(self) -> None:
        self._show_values(self._database.all_settings())
        self._refresh_panels()
        self._say("")

    def _follow(self, event: object) -> None:
        if isinstance(event, SettingsChanged) and self.isVisible():
            self.refresh()

    def _on_profile(self, starts_again: bool) -> None:
        self.refresh()
        self._on_change(starts_again)

    def _on_restored(self) -> None:
        self.refresh()
        self._on_change()

    def _reply_downloaded(self) -> None:
        model = self.fields["replies.model"].currentData()
        self.replies.show_model(model)
        if (
            self._database.get("replies.enabled")
            and model == self._database.get("replies.model")
            and not self.replies.download.is_needed
        ):
            self._on_change(True)

    def _refresh_panels(self) -> None:
        for panel in (self.profiles, *self._panels.values(), self.backup):
            panel.refresh()

    def _show_values(self, values: dict[str, Any]) -> None:
        for key, field in self.fields.items():
            _write(field, values[key])

    def _show_defaults(self) -> None:
        self._show_values({s.key: s.default for s in SETTINGS})
        self._say("Defaults are filled in. Press Save settings to keep them.")

    def save(self) -> bool:
        """Returns whether everything was right."""
        values = {key: _read(field) for key, field in self.fields.items()}
        restart = values["replies.enabled"] != self._database.get("replies.enabled") or (
            values["replies.enabled"]
            and values["replies.model"] != self._database.get("replies.model")
        )
        try:
            self._database.set_many(values)
        except SettingError as error:
            self._say(f"Not saved: {error}", "error")
            return False
        self._refresh_panels()
        try:
            apply_outside(self._database)
        except OSError as error:
            self._say(f"Saved, but starting with the computer can't be changed: {error}", "error")
        else:
            self._say("Settings saved.")
        if restart:
            self._on_change(True)
        else:
            self._on_change()
        return True

    def _say(self, text: str, name: str = "muted") -> None:
        restyle(self.message, name)
        self.message.setText(text)


class _SpinBox(NoScroll, QSpinBox):
    pass


class _DoubleSpinBox(NoScroll, QDoubleSpinBox):
    pass


def _make_field(setting: Setting) -> QWidget:
    if setting.key == "answers.context":
        field = QPlainTextEdit()
        field.setPlaceholderText(
            "You are a voice assistant who helps me control my computer.\n"
            "Speak calmly and explain things in simple steps."
        )
        field.setAccessibleDescription(setting.help)
        field.setTabChangesFocus(True)
        field.setFixedHeight(120)
        return field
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
    line = QLineEdit()
    if setting.longest:
        line.setMaxLength(setting.longest)
    return line


def _read(field: QWidget) -> Any:
    if isinstance(field, QCheckBox):
        return field.isChecked()
    if isinstance(field, ComboBox):
        return field.currentData()
    if isinstance(field, QLineEdit):
        return field.text()
    if isinstance(field, QPlainTextEdit):
        return field.toPlainText()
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
    elif isinstance(field, QPlainTextEdit):
        field.setPlainText(value)
    else:
        field.setValue(value)
