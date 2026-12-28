"""Makes sure that the app runs only once. A second start shows the window of the first."""

import hashlib

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

_ANSWER_MS = 1000


def call(what: str, message: bytes = b"\n") -> bool:
    """Tell the app that runs already. It shows its window for any message with text in it.

    Returns False if there is none. `what` is the same as for OnlyOne.
    """
    socket = QLocalSocket()
    socket.connectToServer(_name(what))
    if not socket.waitForConnected(_ANSWER_MS):
        return False
    socket.write(message)
    socket.waitForBytesWritten(_ANSWER_MS)
    socket.disconnectFromServer()
    return True


def _name(what: str) -> str:
    return f"voiceassist-{hashlib.sha256(what.encode()).hexdigest()[:16]}"


class OnlyOne(QObject):
    called = Signal()  # it was started again

    def __init__(self, what: str) -> None:
        """`what` is what may be used only once, such as the path of a database."""
        super().__init__()
        self._what = what
        self._server = QLocalServer(self)
        self._server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self._server.newConnection.connect(self._on_call)

    def is_first(self, message: bytes) -> bool:
        """If not, tell the first one; see call()."""
        if call(self._what, message or b"\n"):
            return False
        QLocalServer.removeServer(_name(self._what))  # left behind by a crash
        self._server.listen(_name(self._what))
        return True

    def close(self) -> None:
        self._server.close()

    def _on_call(self) -> None:
        while socket := self._server.nextPendingConnection():
            socket.waitForReadyRead(_ANSWER_MS)
            if bytes(socket.readAll().data()).strip():
                self.called.emit()
            socket.deleteLater()
