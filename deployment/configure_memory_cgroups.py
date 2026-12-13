import os
import tempfile
import sys

from pathlib import Path

if len(sys.argv) != 3:
    raise SystemExit("Expected boot and running command line paths")

path = Path(sys.argv[1])
running = Path(sys.argv[2]).read_text().split()

required = (
    "cgroup_enable=memory",
    "cgroup_memory=1",
)

original = path.read_bytes()
lines = original.splitlines()

if len(lines) != 1 or not lines[0].strip():
    raise SystemExit(
        "ERROR: Expected a single nonempty boot command line."
    )

parameters = lines[0].decode("utf-8").split()

if "--" in parameters:
    raise SystemExit(
        "ERROR: Unsupported kernel command line separator."
    )

for parameter in parameters:
    if parameter.startswith("cgroup_disable="):
        disabled = parameter.split("=", 1)[1].split(",")

        if "memory" in disabled or "all" in disabled:
            raise SystemExit(
                "ERROR: Boot configuration explicitly "
                "disables memory cgroups."
            )

    if (
        parameter.startswith("cgroup_memory=")
        and parameter != "cgroup_memory=1"
    ):
        raise SystemExit(
            "ERROR: Conflicting memory cgroup configuration."
        )

missing = [
    parameter
    for parameter in required
    if parameter not in parameters
]

if not missing:
    if all(parameter in running for parameter in required):
        raise SystemExit(
            "ERROR: Memory cgroup boot parameters are active, "
            "but the memory controller is unavailable."
        )

    print("Memory cgroup boot parameters already configured.")
    raise SystemExit(0)

backup = path.with_name("cmdline.txt.betabox-original")

try:
    with backup.open("xb") as file:
        file.write(original)
        file.flush()
        os.fsync(file.fileno())

    print(f"Boot configuration backed up: {backup}")

except FileExistsError:
    print(f"Existing backup preserved: {backup}")

updated = (
    lines[0].rstrip()
    + b" "
    + " ".join(missing).encode("utf-8")
    + b"\n"
)

temporary = None

try:
    with tempfile.NamedTemporaryFile(
        dir=path.parent,
        prefix=".betabox-cmdline-",
        delete=False,
    ) as file:
        temporary = Path(file.name)

        file.write(updated)
        file.flush()
        os.fsync(file.fileno())

    os.replace(temporary, path)
    os.sync()

finally:
    if temporary is not None:
        temporary.unlink(missing_ok=True)

for parameter in missing:
    print(f"Added boot parameter: {parameter}")

print("Memory cgroup boot configuration updated.")
