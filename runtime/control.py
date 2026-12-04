from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Protocol, Self

from .errors import RobotRuntimeControlError, RobotRuntimeError

CONTROL_RENEW_INTERVAL = 0.75


class RuntimeControlClient(Protocol):
    """Client operations required by a managed control session."""

    def acquire_control(self, owner: str) -> str: ...
    def renew_control(self, token: str) -> None: ...
    def release_control(self, token: str) -> None: ...
    def drive_forward(self, token: str, speed: float = 20) -> None: ...
    def drive_backward(self, token: str, speed: float = 20) -> None: ...
    def drive_stop(self, token: str) -> None: ...
    def steering_left(self, token: str, angle: float = 30) -> None: ...
    def steering_right(self, token: str, angle: float = 30) -> None: ...
    def steering_center(self, token: str) -> None: ...
    def steering_angle(self, token: str, angle: float) -> None: ...
    def camera_pan(self, token: str, angle: float, *, smooth: bool = True) -> None: ...
    def camera_tilt(self, token: str, angle: float, *, smooth: bool = True) -> None: ...
    def camera_center(self, token: str, *, smooth: bool = True) -> None: ...


class RobotRuntimeControl:
    """Managed control lease for the Betabox robot runtime."""

    def __init__(self, client: RuntimeControlClient, owner: str) -> None:
        owner_value = owner.strip()
        if not owner_value:
            raise ValueError("owner cannot be empty")
        self.client = client
        self.owner = owner_value
        self._token: str | None = None
        self._closed = False
        self._stop_event = threading.Event()
        self._renew_thread: threading.Thread | None = None

    @property
    def closed(self) -> bool:
        return self._closed

    @property
    def token(self) -> str:
        token = self._token
        if token is None:
            raise RuntimeError("runtime control has not been acquired")
        if self._stop_event.is_set() or self._closed:
            raise RobotRuntimeControlError("runtime control session is no longer active")
        return token

    @property
    def active(self) -> bool:
        return not self._closed and self._token is not None and not self._stop_event.is_set()

    def start(self) -> None:
        if self._closed:
            raise RuntimeError("runtime control session is closed")
        if self._token is not None:
            if self._stop_event.is_set():
                raise RobotRuntimeControlError("runtime control session has failed; create a new session")
            return
        token = self.client.acquire_control(self.owner)
        self._token = token
        self._stop_event.clear()
        thread = threading.Thread(
            target=self._renew_loop,
            name="betabox-runtime-control",
            daemon=True,
        )
        self._renew_thread = thread
        thread.start()

    def _fail_control(self, token: str) -> None:
        """Stop renewals and request revocation; server expiry is the fallback."""
        self._stop_event.set()
        try:
            self.client.release_control(token)
        except RobotRuntimeError:
            pass

    def _renew_loop(self) -> None:
        while not self._stop_event.wait(CONTROL_RENEW_INTERVAL):
            token = self._token
            if token is None:
                return
            try:
                self.client.renew_control(token)
            except RobotRuntimeError:
                self._fail_control(token)
                return

    def _invoke(self, operation: Callable[..., None], *args: object, **kwargs: object) -> None:
        token = self.token
        try:
            operation(token, *args, **kwargs)
        except RobotRuntimeError:
            self._fail_control(token)
            raise
        if not self.active:
            raise RobotRuntimeControlError("runtime control session ended during operation")

    def forward(self, speed: float = 20) -> None:
        self._invoke(self.client.drive_forward, speed)

    def backward(self, speed: float = 20) -> None:
        self._invoke(self.client.drive_backward, speed)

    def stop(self) -> None:
        self._invoke(self.client.drive_stop)

    def left(self, angle: float = 30) -> None:
        self._invoke(self.client.steering_left, angle)

    def right(self, angle: float = 30) -> None:
        self._invoke(self.client.steering_right, angle)

    def center(self) -> None:
        self._invoke(self.client.steering_center)

    def steering_angle(self, angle: float) -> None:
        self._invoke(self.client.steering_angle, angle)

    def camera_pan(self, angle: float, *, smooth: bool = True) -> None:
        self._invoke(self.client.camera_pan, angle, smooth=smooth)

    def camera_tilt(self, angle: float, *, smooth: bool = True) -> None:
        self._invoke(self.client.camera_tilt, angle, smooth=smooth)

    def camera_center(self, *, smooth: bool = True) -> None:
        self._invoke(self.client.camera_center, smooth=smooth)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._stop_event.set()
        thread = self._renew_thread
        self._renew_thread = None
        if thread is not None:
            thread.join(timeout=1.0)
        token = self._token
        self._token = None
        if token is None:
            return
        try:
            self.client.release_control(token)
        except RobotRuntimeError:
            pass

    def __enter__(self) -> Self:
        self.start()
        return self

    def __exit__(self, exc_type: object, exc_value: object, traceback: object) -> None:
        self.close()
