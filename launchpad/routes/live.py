from __future__ import annotations

import asyncio
import time
from collections.abc import Callable

from aiohttp import web

from betabox_robotics.launchpad.auth import (
    LAUNCHPAD_CONTEXT_KEY,
    LaunchpadContext,
    Permission,
)
from betabox_robotics.runtime.client import RobotRuntimeClient

# Read-only live readings for the car project portal's checks.
# Each reading is collected separately so one failing sensor does not hide
# the others. Nothing here takes the control lease or moves the robot.
LIVE_TIMEOUT_SECONDS = 3.0


def _reading(
    collect: Callable[[], object],
) -> dict[str, object]:
    try:
        return {
            "ok": True,
            "value": collect(),
        }
    except Exception as exc:  # noqa: BLE001 - report every failure to the page
        return {
            "ok": False,
            "error": str(exc) or type(exc).__name__,
        }


def collect_live(
    *,
    include_ultrasonic: bool,
) -> dict[str, object]:
    client = RobotRuntimeClient(
        timeout=LIVE_TIMEOUT_SECONDS,
    )

    payload: dict[str, object] = {
        "time": time.time(),
        "activity": _reading(client.activity),
        "battery": _reading(client.battery_voltage),
        "grayscale": _reading(lambda: list(client.grayscale_values())),
        "drive": _reading(client.drive_status),
        "camera_mount": _reading(client.camera_mount_status),
    }

    if include_ultrasonic:
        payload["ultrasonic"] = _reading(
            lambda: client.ultrasonic_distance(samples=3),
        )

    return payload


async def live_api(
    request: web.Request,
) -> web.Response:
    context: LaunchpadContext = request[LAUNCHPAD_CONTEXT_KEY]

    context.require(Permission.STATUS)

    payload = await asyncio.to_thread(
        collect_live,
        include_ultrasonic=request.query.get("ultrasonic") == "1",
    )

    return web.json_response(payload)


def setup_live_routes(
    app: web.Application,
) -> None:
    _ = app.router.add_get(
        "/api/live",
        live_api,
        name="live-api",
    )
