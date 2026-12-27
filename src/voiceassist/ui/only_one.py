"""Makes sure that the app runs only once. A second start shows the window of the first."""

import hashlib

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

_ANSWER_MS = 1000


class OnlyOne(QObject):
    called = Signal()  # it was started again

    def __init__(self, what: str) -> None:
        """`what` is what may be used only once, such as the path of a database."""
        super().__init__()
        self._name = f"voiceassist-{hashlib.sha256(what.encode()).hexdigest()[:16]}"
        self._server = QLocalServer(self)
        self._server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self._server.newConnection.connect(self._on_call)

    def is_first(self, message: bytes) -> bool:
        """If not, tell the first one. It shows its window for any message with text in it."""
        socket = QLocalSocket()
        socket.connectToServer(self._name)
        if socket.waitForConnected(_ANSWER_MS):
            socket.write(message or b"\n")
            socket.waitForBytesWritten(_ANSWER_MS)
            socket.disconnectFromServer()
            return False
        QLocalServer.removeServer(self._name)  # left behind by a crash
        self._server.listen(self._name)
        return True

    def close(self) -> None:
        self._server.close()

    def _on_call(self) -> None:
        while socket := self._server.nextPendingConnection():
            socket.waitForReadyRead(_ANSWER_MS)
            if bytes(socket.readAll().data()).strip():
                self.called.emit()
            socket.deleteLater()
