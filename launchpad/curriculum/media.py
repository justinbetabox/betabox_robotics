"""HTTP responses for validated curriculum assets."""

import re

from pathlib import PurePosixPath

from aiohttp import web


def parse_byte_range(value, size):
    """Convert a single HTTP byte range to inclusive bounds."""

    match = re.fullmatch(
        r"bytes=([0-9]*)-([0-9]*)",
        value,
    )

    if match is None or size == 0:
        raise ValueError("Invalid byte range.")

    first, last = match.groups()

    if not first:
        if not last or int(last) == 0:
            raise ValueError("Invalid suffix range.")

        length = min(int(last), size)

        return size - length, size - 1

    start = int(first)
    end = int(last) if last else size - 1

    if start >= size or end < start:
        raise ValueError("Unsatisfiable byte range.")

    return start, min(end, size - 1)


def asset_response(request, asset, data):
    """Serve verified asset bytes with appropriate headers."""

    size = len(data)
    path = PurePosixPath(asset["path"])

    headers = {
        "Accept-Ranges": "bytes",
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "no-store",
        "Cross-Origin-Resource-Policy": "same-origin",
    }

    category = path.parts[1]

    if category == "downloads":
        headers["Content-Disposition"] = (
            f'attachment; filename="{path.name}"'
        )
        headers["Content-Security-Policy"] = "sandbox"

    range_value = request.headers.get("Range")

    # No conditional range requests until we implement
    # production release validators such as ETags.
    if (
        request.method == "GET"
        and range_value
        and not request.headers.get("If-Range")
    ):
        try:
            start, end = parse_byte_range(
                range_value,
                size,
            )

        except ValueError:
            headers["Content-Range"] = f"bytes */{size}"

            return web.Response(
                status=416,
                headers=headers,
            )

        headers["Content-Range"] = (
            f"bytes {start}-{end}/{size}"
        )

        return web.Response(
            status=206,
            body=data[start:end + 1],
            content_type=asset["media_type"],
            headers=headers,
        )

    return web.Response(
        body=data,
        content_type=asset["media_type"],
        headers=headers,
    )
