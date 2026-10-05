"""Enforce the confirmed local origin at the socket layer, including redirects."""
import asyncio

from tester.backend.local_target import local_origin
from tester.backend.public_network import PublicProxy


class LocalProxy(PublicProxy):
    def __init__(self, target_url):
        super().__init__()
        self.origin = local_origin(target_url)

    def validate_tunnel(self, url):
        if local_origin(url) != self.origin:
            raise ValueError("Only the confirmed localhost origin is permitted.")

    async def connect(self, url):
        self.validate_tunnel(url)
        _, host, port = self.origin
        addresses = ["127.0.0.1", "::1"] if host == "localhost" else [host]
        for address in addresses:
            try:
                return await asyncio.wait_for(asyncio.open_connection(address, port), 5)
            except (OSError, TimeoutError):
                continue
        raise OSError("The local application is not running at the confirmed address.")
