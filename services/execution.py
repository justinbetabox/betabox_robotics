from __future__ import annotations

import json
import os
import selectors
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass
from pathlib import Path

# Maximum wall-clock runtime for a Python program.
# Keep the systemd runtime and Launchpad request
# deadlines longer than this limit.
EXECUTION_TIMEOUT = 90.0
PROCESS_POLL_INTERVAL = 0.1

MAX_SOURCE_BYTES = 64 * 1024
MAX_OUTPUT_BYTES = 64 * 1024


@dataclass(frozen=True, slots=True)
class ExecutionResult:
    output: str
    exit_code: int
    duration: float
    timed_out: bool
    output_limited: bool


def python_command(
    source_path: Path,
) -> list[str]:
    return [
        "/opt/betabox/venv/bin/python",
        "-I",
        "-B",
        "-u",
        str(source_path),
    ]


def execute_python(
    source: str,
) -> ExecutionResult:
    if not isinstance(source, str):
        raise TypeError("source must be a string")

    source_bytes = source.encode("utf-8")

    if len(source_bytes) > MAX_SOURCE_BYTES:
        raise ValueError("Source code exceeds size limit")

    started = time.monotonic()
    deadline = started + EXECUTION_TIMEOUT

    output = bytearray()

    timed_out = False
    output_limited = False

    with tempfile.TemporaryDirectory(
        prefix="betabox-python-",
    ) as directory:
        source_path = Path(directory) / "program.py"
        source_path.write_bytes(source_bytes)

        process = subprocess.Popen(
            python_command(source_path),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            close_fds=True,
        )

        assert process.stdout is not None

        try:
            with selectors.DefaultSelector() as selector:
                selector.register(
                    process.stdout,
                    selectors.EVENT_READ,
                )

                while True:
                    remaining = deadline - time.monotonic()

                    if remaining <= 0:
                        timed_out = True
                        break

                    process_finished = process.poll() is not None

                    wait_time = (
                        0.0
                        if process_finished
                        else min(
                            remaining,
                            PROCESS_POLL_INTERVAL,
                        )
                    )

                    events = selector.select(wait_time)

                    if not events:
                        if process_finished:
                            break

                        continue

                    chunk = os.read(
                        process.stdout.fileno(),
                        4096,
                    )

                    if not chunk:
                        break

                    available = MAX_OUTPUT_BYTES - len(output)

                    output.extend(chunk[:available])

                    if len(chunk) > available:
                        output_limited = True
                        break

            if not timed_out and not output_limited:
                try:
                    process.wait(
                        timeout=max(
                            0.0,
                            deadline - time.monotonic(),
                        ),
                    )
                except subprocess.TimeoutExpired:
                    timed_out = True

        finally:
            if process.poll() is None:
                process.kill()

            process.stdout.close()
            exit_code = process.wait(timeout=2.0)

    return ExecutionResult(
        output=output.decode(
            "utf-8",
            errors="replace",
        ),
        exit_code=exit_code,
        duration=round(
            time.monotonic() - started,
            3,
        ),
        timed_out=timed_out,
        output_limited=output_limited,
    )


def main() -> int:
    source = sys.stdin.buffer.read(
        MAX_SOURCE_BYTES + 1,
    )

    if len(source) > MAX_SOURCE_BYTES:
        raise ValueError("Source code exceeds size limit")

    result = execute_python(
        source.decode("utf-8"),
    )

    print(
        json.dumps(
            asdict(result),
            indent=4,
        ),
    )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
