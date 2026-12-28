"""What the settings change on this computer, apart from the assistant itself."""

from voiceassist import accessibility, autostart
from voiceassist.storage.database import Database


def apply_outside(database: Database) -> None:
    autostart.switch(database.get("window.autostart"))
    accessibility.apply(database)
