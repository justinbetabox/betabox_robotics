from __future__ import annotations

import grp
import os
import pwd
import queue
import select
import socket
import struct
import threading
import time
from pathlib import Path

from betabox_robotics.camera.exceptions import CameraMountError
from betabox_robotics.sensors import SensorError
from betabox_robotics.services.accounts import STUDENT_USERNAMES

from .errors import RobotRuntimeError
from .protocol import (
    PROTOCOL_VERSION,
    RUNTIME_SOCKET_GROUP,
    RUNTIME_SOCKET_MODE,
    RUNTIME_SOCKET_PATH,
    RuntimeRequest,
    RuntimeResponse,
    decode_request,
    encode_response,
)
from .runtime import RobotRuntime

REQUEST_LIMIT = 64 * 1024

RUNTIME_POLL_INTERVAL = 0.1

CONNECTION_IO_TIMEOUT = 0.25
HARDWARE_QUEUE_LIMIT = 1
HARDWARE_QUEUE_TIMEOUT = 0.25
HARDWARE_POLL_INTERVAL = 0.05

STANDARD_RUNTIME_ACCOUNTS = STUDENT_USERNAMES | frozenset(
    {"guest", "admin"}
)

STANDARD_RUNTIME_COMMANDS = frozenset(
    {
        "ping",
        "status",
        "calibration_get",
        "battery",
        "grayscale",
        "ultrasonic",
        "drive_status",
        "acquire_control",
        "release_control",
        "renew_control",
        "drive_forward",
        "drive_backward",
        "drive_stop",
        "steering_left",
        "steering_right",
        "steering_center",
        "steering_angle",
        "camera_mount_status",
        "camera_pan",
        "camera_tilt",
        "camera_center",
    }
)

CONTROL_OPERATION_COMMANDS = frozenset({
    "drive_forward", "drive_backward", "drive_stop",
    "steering_left", "steering_right", "steering_center", "steering_angle",
    "camera_pan", "camera_tilt", "camera_center",
    "calibration_steering_preview", "calibration_camera_preview",
    "calibration_motor_preview",
})
TOKEN_COMMANDS = CONTROL_OPERATION_COMMANDS | {"renew_control", "release_control"}


class RobotRuntimeServer:
    """Local Unix-socket server for the Betabox robot runtime."""

    runtime: RobotRuntime
    socket_path: Path

    _socket: socket.socket | None
    _running: bool

    def __init__(
        self,
        runtime: RobotRuntime | None = None,
        *,
        socket_path: Path = RUNTIME_SOCKET_PATH,
    ) -> None:
        self.runtime = runtime if runtime is not None else RobotRuntime()
        self.socket_path = Path(socket_path)

        self._socket = None
        self._running = False
        self._shutdown_requested = False
        self._dispatch_stop = threading.Event()
        self._dispatcher: threading.Thread | None = None
        self._dispatch_error: BaseException | None = None
        self._hardware_requests: queue.Queue[
            tuple[socket.socket, RuntimeRequest, float, int]
        ] = queue.Queue(maxsize=HARDWARE_QUEUE_LIMIT)
        self._release_requests: queue.Queue[socket.socket] = queue.Queue(maxsize=1)

    @staticmethod
    def _peer_credentials(
        connection: socket.socket,
    ) -> tuple[int, int, int]:
        """Return kernel-provided peer PID, UID and GID."""

        credential_format = "iII"

        credentials = connection.getsockopt(
            socket.SOL_SOCKET,
            socket.SO_PEERCRED,
            struct.calcsize(credential_format),
        )

        pid, uid, gid = struct.unpack(
            credential_format,
            credentials,
        )

        return pid, uid, gid

    @staticmethod
    def _authorize_peer(
        uid: int,
        command: str,
    ) -> None:
        """Authorize a command using authenticated Linux identity."""

        try:
            username = pwd.getpwuid(uid).pw_name
        except KeyError as exc:
            raise RobotRuntimeError(
                "unknown runtime client account"
            ) from exc

        if username == "system":
            return

        if username not in STANDARD_RUNTIME_ACCOUNTS:
            raise RobotRuntimeError(
                "runtime client account is not authorized"
            )

        if command not in STANDARD_RUNTIME_COMMANDS:
            raise RobotRuntimeError(
                f"runtime command is not authorized: {command}"
            )

    @staticmethod
    def _string_param(
        request: RuntimeRequest,
        name: str,
    ) -> str:
        value = request.params.get(name)

        if not isinstance(
            value,
            str,
        ):
            raise TypeError(f"runtime parameter {name} must be a string")

        result = value.strip()

        if not result:
            raise ValueError(f"runtime parameter {name} cannot be empty")

        return result

    @staticmethod
    def _number_param(
        request: RuntimeRequest,
        name: str,
    ) -> float:
        value = request.params.get(name)

        if isinstance(value, bool) or not isinstance(
            value,
            int | float,
        ):
            raise TypeError(f"runtime parameter {name} must be a number")

        return float(value)

    @staticmethod
    def _integer_param(
        request: RuntimeRequest,
        name: str,
        *,
        default: int | None = None,
    ) -> int:
        value = request.params.get(name)

        if value is None and default is not None:
            return default

        if isinstance(value, bool) or not isinstance(
            value,
            int,
        ):
            raise TypeError(f"runtime parameter {name} must be an integer")

        return value

    @staticmethod
    def _boolean_param(
        request: RuntimeRequest,
        name: str,
        *,
        default: bool | None = None,
    ) -> bool:
        value = request.params.get(name)

        if value is None and default is not None:
            return default

        if not isinstance(
            value,
            bool,
        ):
            raise TypeError(f"runtime parameter {name} must be a boolean")

        return value

    @property
    def running(
        self,
    ) -> bool:
        return self._running

    def start(
        self,
    ) -> None:
        """Start the runtime and bind the local socket."""

        if self._running:
            return

        self.runtime.start()

        try:
            self._prepare_socket_directory()
            self._remove_stale_socket()

            server_socket = socket.socket(
                socket.AF_UNIX,
                socket.SOCK_STREAM,
            )

            try:
                server_socket.bind(str(self.socket_path))
                self._configure_socket_permissions()
                server_socket.listen()
                server_socket.settimeout(
                    RUNTIME_POLL_INTERVAL,
                )
            except (
                OSError,
                RuntimeError,
            ):
                server_socket.close()
                raise

            self._socket = server_socket
            self._running = True

        except (
            OSError,
            RuntimeError,
        ):
            self.runtime.stop()
            raise

    def request_shutdown(self) -> None:
        """Signal-handler-safe request: no locks, I/O, or hardware access."""
        self._shutdown_requested = True

    def _stopping(self) -> bool:
        return self._shutdown_requested or self._dispatch_stop.is_set()

    def serve_forever(self) -> None:
        """Keep hardware operations on this thread; dispatch socket I/O separately."""
        if self._shutdown_requested:
            return
        if not self._running:
            self.start()
        server_socket = self._socket
        if server_socket is None:
            raise RuntimeError("runtime server socket is not available")

        self._dispatch_stop.clear()
        self._dispatch_error = None
        self._dispatcher = threading.Thread(
            target=self._dispatch_connections,
            args=(server_socket,),
            name="betabox-runtime-dispatch",
        )
        self._dispatcher.start()
        try:
            while not self._stopping():
                self.runtime.poll()
                if self._stopping():
                    break
                # A release is acknowledged only after a hardware-thread poll
                # has completed the physical stop, including if a checkpoint
                # already stopped it during the preceding operation.
                try:
                    release = self._release_requests.get_nowait()
                except queue.Empty:
                    pass
                else:
                    with release:
                        self.runtime.poll()
                        self._send_response(release, self._success())
                    continue

                try:
                    connection, request, queued_at, peer_uid = self._hardware_requests.get(
                        timeout=HARDWARE_POLL_INTERVAL,
                    )
                except queue.Empty:
                    continue
                with connection:
                    self.runtime.poll()
                    if self._stopping():
                        break
                    if time.monotonic() - queued_at >= HARDWARE_QUEUE_TIMEOUT:
                        self._send_response(
                            connection, self._error("hardware request expired in queue")
                        )
                        continue
                    if self._peer_closed(connection):
                        continue
                    with self.runtime.operation_guard(
                        lambda: self._stopping() or self._peer_closed(connection)
                    ):
                        response = self._safe_handle_request(request, peer_uid=peer_uid)
                    self.runtime.poll()
                    if self._stopping() or self._peer_closed(connection):
                        self._cancel_request_lease(request, response, peer_uid=peer_uid)
                        continue
                    if not self._send_response(connection, response):
                        self._cancel_request_lease(request, response, peer_uid=peer_uid)
            if self._dispatch_error is not None:
                raise RuntimeError(
                    "runtime socket dispatcher failed"
                ) from self._dispatch_error
        finally:
            self.stop()

    def _cancel_request_lease(
        self, request: RuntimeRequest, response: RuntimeResponse, *, peer_uid: int
    ) -> None:
        """Hardware-thread-only: revoke only this peer's lease if its reply was lost."""
        if request.command == "acquire_control":
            if not response.ok:
                return
            result = response.result
            token = result.get("token") if isinstance(result, dict) else None
        elif request.command in CONTROL_OPERATION_COMMANDS:
            token = request.params.get("token")
        else:
            return
        if not isinstance(token, str):
            return
        try:
            self.runtime.authorize_control_peer(token, peer_uid)
            self.runtime.request_control_release(token)
        except (RobotRuntimeError, TypeError, ValueError):
            # Never revoke another account's lease on a failed reply.
            return
        self.runtime.poll()

    def _stop_dispatcher(self) -> None:
        self._dispatch_stop.set()
        dispatcher = self._dispatcher
        self._dispatcher = None
        if dispatcher is not None:
            dispatcher.join()
        for pending in (self._hardware_requests, self._release_requests):
            while True:
                try:
                    item = pending.get_nowait()
                except queue.Empty:
                    break
                connection = item[0] if isinstance(item, tuple) else item
                connection.close()

    def stop(self) -> None:
        """Stop the dispatcher and release hardware on the hardware owner thread."""
        self.request_shutdown()
        self._dispatch_stop.set()
        was_running = self._running
        self._running = False
        server_socket = self._socket
        self._socket = None
        # Stop hardware before waiting for socket cleanup; the dispatcher
        # never writes hardware. Only the hardware owner calls stop().
        try:
            if was_running:
                self.runtime.stop()
        finally:
            if server_socket is not None:
                server_socket.close()
            try:
                self._stop_dispatcher()
            finally:
                if was_running:
                    self._remove_stale_socket()

    def close(self) -> None:
        self.stop()

    @staticmethod
    def _success() -> RuntimeResponse:
        return RuntimeResponse(version=PROTOCOL_VERSION, ok=True, result=None)

    @staticmethod
    def _error(message: str) -> RuntimeResponse:
        return RuntimeResponse(version=PROTOCOL_VERSION, ok=False, error=message)

    @staticmethod
    def _peer_closed(connection: socket.socket) -> bool:
        # POLLHUP means the peer fully closed; a write-half-close is permitted.
        poller = select.poll()
        poller.register(connection, select.POLLHUP | select.POLLERR | select.POLLNVAL)
        return bool(poller.poll(0))

    @staticmethod
    def _send_response(connection: socket.socket, response: RuntimeResponse) -> bool:
        try:
            connection.settimeout(CONNECTION_IO_TIMEOUT)
            connection.sendall(encode_response(response))
        except OSError:
            return False
        return True

    def _safe_handle_request(
        self, request: RuntimeRequest, *, peer_uid: int | None = None
    ) -> RuntimeResponse:
        try:
            if peer_uid is None:
                return self._handle_request(request)
            return self._handle_request(request, peer_uid=peer_uid)
        except (
            RobotRuntimeError,
            SensorError,
            CameraMountError,
            TypeError,
            ValueError,
        ) as exc:
            return self._error(str(exc))

    def _dispatch_connections(self, server_socket: socket.socket) -> None:
        """Socket thread: never call a hardware operation or runtime.poll()."""
        try:
            while not self._stopping():
                try:
                    connection, _ = server_socket.accept()
                except TimeoutError:
                    continue
                except OSError:
                    if self._stopping():
                        break
                    raise
                transferred = False
                try:
                    try:
                        peer_pid, peer_uid, peer_gid = self._peer_credentials(
                            connection
                        )
                    except (OSError, struct.error):
                        self._send_response(
                            connection,
                            self._error("unable to authenticate runtime client"),
                        )
                        continue

                    try:
                        request = self._read_request(connection)
                    except OSError:
                        continue
                    except (TypeError, ValueError) as exc:
                        self._send_response(connection, self._error(str(exc)))
                        continue
                    if self._stopping() or self._peer_closed(connection):
                        continue
                    try:
                        self._authorize_peer(
                            peer_uid,
                            request.command,
                        )
                    except RobotRuntimeError as exc:
                        self._send_response(
                            connection,
                            self._error(str(exc)),
                        )
                        continue

                    if request.command in ("ping", "renew_control"):
                        self._send_response(
                            connection, self._safe_handle_request(request, peer_uid=peer_uid)
                        )
                    elif request.command == "release_control":
                        try:
                            token = self._string_param(request, "token")
                            self.runtime.authorize_control_peer(token, peer_uid)
                            self.runtime.request_control_release(token)
                        except (RobotRuntimeError, TypeError, ValueError) as exc:
                            self._send_response(connection, self._error(str(exc)))
                            continue
                        try:
                            self._release_requests.put_nowait(connection)
                            transferred = True
                        except queue.Full:
                            # The lease is already invalid, so a busy reply
                            # cannot undo the pending emergency stop.
                            self._send_response(
                                connection, self._error("release already pending")
                            )
                    else:
                        try:
                            self._hardware_requests.put_nowait(
                                (connection, request, time.monotonic(), peer_uid)
                            )
                            transferred = True
                        except queue.Full:
                            self._send_response(
                                connection, self._error("robot hardware busy")
                            )
                finally:
                    if not transferred:
                        connection.close()
        except BaseException as exc:
            self._dispatch_error = exc
            self._dispatch_stop.set()

    def _read_request(
        self,
        connection: socket.socket,
    ) -> RuntimeRequest:
        data = bytearray()

        deadline = time.monotonic() + CONNECTION_IO_TIMEOUT

        while True:
            remaining = deadline - time.monotonic()

            if remaining <= 0:
                raise TimeoutError("runtime request deadline exceeded")

            connection.settimeout(remaining)

            chunk = connection.recv(4096)

            if not chunk:
                break

            data.extend(chunk)

            if len(data) > REQUEST_LIMIT:
                raise ValueError("runtime request is too large")

            if b"\n" in chunk:
                break

        if not data:
            raise ValueError("runtime request is empty")

        line, _, _ = bytes(data).partition(b"\n")

        return decode_request(line)

    def _handle_request(
        self,
        request: RuntimeRequest,
        *,
        peer_uid: int | None = None,
    ) -> RuntimeResponse:
        # None is reserved for trusted in-process callers/tests. Every socket
        # request supplies its kernel-authenticated UID.
        if peer_uid is not None and request.command in TOKEN_COMMANDS:
            token = self._string_param(request, "token")
            self.runtime.authorize_control_peer(token, peer_uid)

        if request.command == "ping":
            return RuntimeResponse(
                version=PROTOCOL_VERSION,
                ok=True,
                result="pong",
            )

        if request.command == "acquire_control":
            owner = self._string_param(
                request,
                "owner",
            )

            if peer_uid is None:
                token = self.runtime.acquire_control(owner)
            else:
                token = self.runtime.acquire_control(owner, peer_uid=peer_uid)

            return RuntimeResponse(
                version=PROTOCOL_VERSION,
                ok=True,
                result={
                    "token": token,
                },
            )

        if request.command == "release_control":
            token = self._string_param(
                request,
                "token",
            )

            self.runtime.release_control(token)

            return RuntimeResponse(
                version=PROTOCOL_VERSION,
                ok=True,
                result=None,
            )

        if request.command == "renew_control":
            token = self._string_param(
                request,
                "token",
            )

            self.runtime.renew_control(token)

            return RuntimeResponse(
                version=PROTOCOL_VERSION,
                ok=True,
                result=None,
            )

        if request.command == "status":
            return RuntimeResponse(
                version=PROTOCOL_VERSION,
                ok=True,
                result=self.runtime.status().to_dict(),
            )

        if request.command == "battery":
            return RuntimeResponse(
                version=PROTOCOL_VERSION,
                ok=True,
                result={
                    "voltage": self.runtime.battery_voltage(),
                },
            )

        if request.command == "grayscale":
            values = self.runtime.grayscale_values()

            return RuntimeResponse(
                version=PROTOCOL_VERSION,
                ok=True,
                result={
                    "left": values[0],
                    "middle": values[1],
                    "right": values[2],
                },
            )

        if request.command == "ultrasonic":
            samples = self._integer_param(
                request,
                "samples",
                default=10,
            )

            return RuntimeResponse(
                version=PROTOCOL_VERSION,
                ok=True,
                result={
                    "distance_cm": self.runtime.ultrasonic_distance(
                        samples=samples,
                    ),
                },
            )

        if request.command == "calibration_get":
            return RuntimeResponse(
                version=PROTOCOL_VERSION,
                ok=True,
                result=self.runtime.saved_calibration().to_dict(),
            )

        if request.command == "drive_status":
            return RuntimeResponse(
                version=PROTOCOL_VERSION,
                ok=True,
                result=self.runtime.drive_status(),
            )

        if request.command == "drive_stop":
            token = self._string_param(
                request,
                "token",
            )

            self.runtime.drive_stop(token)

            return RuntimeResponse(
                version=PROTOCOL_VERSION,
                ok=True,
                result=None,
            )

        if request.command == "steering_center":
            token = self._string_param(
                request,
                "token",
            )

            self.runtime.steering_center(token)

            return RuntimeResponse(
                version=PROTOCOL_VERSION,
                ok=True,
                result=None,
            )

        if request.command == "steering_left":
            token = self._string_param(
                request,
                "token",
            )
            angle = self._number_param(
                request,
                "angle",
            )

            self.runtime.steering_left(
                token,
                angle=angle,
            )

            return RuntimeResponse(
                version=PROTOCOL_VERSION,
                ok=True,
                result=None,
            )

        if request.command == "steering_right":
            token = self._string_param(
                request,
                "token",
            )
            angle = self._number_param(
                request,
                "angle",
            )

            self.runtime.steering_right(
                token,
                angle=angle,
            )

            return RuntimeResponse(
                version=PROTOCOL_VERSION,
                ok=True,
                result=None,
            )

        if request.command == "steering_angle":
            token = self._string_param(
                request,
                "token",
            )
            angle = self._number_param(
                request,
                "angle",
            )

            self.runtime.steering_angle(
                token,
                angle,
            )

            return RuntimeResponse(
                version=PROTOCOL_VERSION,
                ok=True,
                result=None,
            )

        if request.command == "drive_forward":
            token = self._string_param(
                request,
                "token",
            )
            speed = self._number_param(
                request,
                "speed",
            )

            self.runtime.drive_forward(
                token,
                speed=speed,
            )

            return RuntimeResponse(
                version=PROTOCOL_VERSION,
                ok=True,
                result=None,
            )

        if request.command == "drive_backward":
            token = self._string_param(
                request,
                "token",
            )
            speed = self._number_param(
                request,
                "speed",
            )

            self.runtime.drive_backward(
                token,
                speed=speed,
            )

            return RuntimeResponse(
                version=PROTOCOL_VERSION,
                ok=True,
                result=None,
            )

        if request.command == "camera_mount_status":
            return RuntimeResponse(
                version=PROTOCOL_VERSION,
                ok=True,
                result=self.runtime.camera_mount_status(),
            )

        if request.command == "camera_pan":
            token = self._string_param(
                request,
                "token",
            )
            angle = self._number_param(
                request,
                "angle",
            )
            smooth = self._boolean_param(
                request,
                "smooth",
                default=True,
            )

            self.runtime.camera_pan(
                token,
                angle,
                smooth=smooth,
            )

            return RuntimeResponse(
                version=PROTOCOL_VERSION,
                ok=True,
                result=None,
            )

        if request.command == "camera_tilt":
            token = self._string_param(
                request,
                "token",
            )
            angle = self._number_param(
                request,
                "angle",
            )
            smooth = self._boolean_param(
                request,
                "smooth",
                default=True,
            )

            self.runtime.camera_tilt(
                token,
                angle,
                smooth=smooth,
            )

            return RuntimeResponse(
                version=PROTOCOL_VERSION,
                ok=True,
                result=None,
            )

        if request.command == "camera_center":
            token = self._string_param(
                request,
                "token",
            )
            smooth = self._boolean_param(
                request,
                "smooth",
                default=True,
            )

            self.runtime.camera_center(
                token,
                smooth=smooth,
            )

            return RuntimeResponse(
                version=PROTOCOL_VERSION,
                ok=True,
                result=None,
            )

        if request.command == "calibration_steering_preview":
            token = self._string_param(
                request,
                "token",
            )
            offset = self._number_param(
                request,
                "offset",
            )

            self.runtime.preview_steering_calibration(
                token,
                offset,
            )

            return RuntimeResponse(
                version=PROTOCOL_VERSION,
                ok=True,
                result=None,
            )

        if request.command == "calibration_camera_preview":
            token = self._string_param(
                request,
                "token",
            )
            pan_offset = self._number_param(
                request,
                "pan_offset",
            )
            tilt_offset = self._number_param(
                request,
                "tilt_offset",
            )

            self.runtime.preview_camera_calibration(
                token,
                pan_offset=pan_offset,
                tilt_offset=tilt_offset,
            )

            return RuntimeResponse(
                version=PROTOCOL_VERSION,
                ok=True,
                result=None,
            )

        if request.command == "calibration_motor_preview":
            token = self._string_param(
                request,
                "token",
            )
            left_trim = self._number_param(
                request,
                "left_trim",
            )
            right_trim = self._number_param(
                request,
                "right_trim",
            )
            steering_offset = self._number_param(
                request,
                "steering_offset",
            )

            self.runtime.preview_motor_calibration(
                token,
                left_trim=left_trim,
                right_trim=right_trim,
                steering_offset=steering_offset,
            )

            return RuntimeResponse(
                version=PROTOCOL_VERSION,
                ok=True,
                result=None,
            )

        raise ValueError(f"unsupported runtime command: {request.command}")

    def _prepare_socket_directory(
        self,
    ) -> None:
        directory = self.socket_path.parent

        directory.mkdir(
            parents=True,
            exist_ok=True,
        )

    def _configure_socket_permissions(
        self,
    ) -> None:
        try:
            group = grp.getgrnam(RUNTIME_SOCKET_GROUP)
        except KeyError as exc:
            raise RuntimeError(
                f"Required Linux group does not exist: {RUNTIME_SOCKET_GROUP}"
            ) from exc

        os.chown(
            self.socket_path,
            -1,
            group.gr_gid,
        )
        os.chmod(
            self.socket_path,
            RUNTIME_SOCKET_MODE,
        )

    def _remove_stale_socket(
        self,
    ) -> None:
        try:
            self.socket_path.unlink()
        except FileNotFoundError:
            return
