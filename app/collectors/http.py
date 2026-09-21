import asyncio

import httpx


class FetchError(Exception):
    """Public error deliberately excludes remote content and URLs."""


async def fetch(
    client: httpx.AsyncClient,
    url: str,
    max_bytes: int = 2_000_000,
    *,
    headers: dict[str, str] | None = None,
) -> bytes:
    for attempt in range(3):
        try:
            async with client.stream(
                "GET", url, follow_redirects=True, headers=headers
            ) as response:
                if response.status_code == 429 or response.status_code >= 500:
                    if attempt < 2:
                        await asyncio.sleep(0.25 * 2**attempt)
                        continue
                response.raise_for_status()
                chunks = bytearray()
                async for chunk in response.aiter_bytes():
                    chunks.extend(chunk)
                    if len(chunks) > max_bytes:
                        raise FetchError("Response exceeds size limit")
                return bytes(chunks)
        except httpx.TransportError:
            if attempt == 2:
                raise FetchError("Source transport failed") from None
            await asyncio.sleep(0.25 * 2**attempt)
        except httpx.HTTPStatusError:
            raise FetchError("Source returned an unsuccessful status") from None
    raise FetchError("Source retries exhausted")
