"""Public HTTP(S) egress with DNS validation and connections pinned to checked IPs."""
import asyncio
import ipaddress
import socket
from urllib.parse import urlsplit

from tester.backend import settings


def public_ip(value):
    ip = ipaddress.ip_address(value)
    if not ip.is_global or ip.is_multicast or ip.is_reserved:
        return False
    if ip.version == 6:
        if ip.ipv4_mapped or ip.sixtofour or ip.teredo or ip in ipaddress.ip_network('64:ff9b::/96'):
            return False
    return True


def public_url(url):
    p = urlsplit(url)
    if p.scheme not in {'http', 'https'} or not p.hostname or p.username or p.password:
        raise ValueError('Enter a public HTTP or HTTPS application URL without credentials.')
    host = p.hostname.rstrip('.').lower()
    if '%' in host or '\\' in url or any(ord(c) < 33 for c in url):
        raise ValueError('Enter a valid public application URL.')
    if host == 'localhost' or host.endswith(('.localhost', '.local', '.internal')) or '.' not in host and ':' not in host:
        raise ValueError('The cloud tester cannot reach localhost or a private network. Use a public URL, or run the tester on your computer.')
    if p.port not in {None, 80, 443}:
        raise ValueError('Public testing supports the standard HTTP and HTTPS ports (80 and 443).')
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        if not public_ip(host):
            raise ValueError('Local and private network addresses cannot be tested from the cloud.')
    return p


async def public_addresses(host, port):
    infos = await asyncio.wait_for(asyncio.get_running_loop().getaddrinfo(
        host, port, type=socket.SOCK_STREAM), 10)
    if not infos or any(not public_ip(info[4][0]) for info in infos):
        raise ValueError('This hostname resolves to a private or unsupported address.')
    return list(dict.fromkeys((info[0], info[4][0]) for info in infos))


async def validate_public_dns(url):
    p = public_url(url)
    await public_addresses(p.hostname, p.port or (443 if p.scheme == 'https' else 80))


class PublicProxy:
    def __init__(self, allow_demo=False):
        self.allow_demo = allow_demo
        self.server = None
        self.tasks = set()
        self.slots = asyncio.Semaphore(24)

    async def start(self):
        self.server = await asyncio.start_server(self.handle, '127.0.0.1', 0, limit=65536)
        return f'http://127.0.0.1:{self.server.sockets[0].getsockname()[1]}'

    async def close(self):
        if self.server:
            self.server.close()
            await self.server.wait_closed()
        for task in list(self.tasks):
            task.cancel()
        await asyncio.gather(*list(self.tasks), return_exceptions=True)

    async def connect(self, url):
        from tester.backend.access import matches_scope
        p = urlsplit(url)
        # Only a built-in-demo run can access its exact local demo path.
        if self.allow_demo and matches_scope(url, settings.DEMO_URL):
            return await asyncio.open_connection('127.0.0.1', p.port or 80)
        p = public_url(url)
        port = p.port or (443 if p.scheme == 'https' else 80)
        addresses = await public_addresses(p.hostname, port)
        for family, address in addresses:
            try:
                # Numeric address: never let the HTTP client resolve the host again.
                return await asyncio.wait_for(asyncio.open_connection(address, port, family=family), 10)
            except (OSError, TimeoutError):
                continue
        raise OSError('Public host is unreachable')

    def validate_tunnel(self, url):
        p = public_url(url)
        if (p.port or 443) != 443:
            raise ValueError('Unsupported tunnel port')

    async def handle(self, reader, writer):
        task = asyncio.current_task()
        self.tasks.add(task)
        remote = None
        pumps = []
        try:
            async with self.slots:
                async with asyncio.timeout(90):
                    head = await reader.readuntil(b'\r\n\r\n')
                    lines = head.decode('iso-8859-1').split('\r\n')
                    method, target, version = lines[0].split(' ')
                    if method == 'CONNECT':
                        url = 'https://' + target + '/'
                        self.validate_tunnel(url)
                        upstream, remote = await self.connect(url)
                        writer.write(b'HTTP/1.1 200 Connection Established\r\n\r\n')
                    else:
                        p = urlsplit(target)
                        if p.scheme != 'http':
                            raise ValueError('HTTP absolute URL required')
                        upstream, remote = await self.connect(target)
                        path = p.path or '/'
                        if p.query:
                            path += '?' + p.query
                        headers = []
                        for line in lines[1:]:
                            if not line:
                                continue
                            name, value = line.split(':', 1)
                            if name.lower() not in {'host', 'connection', 'proxy-connection', 'proxy-authorization'}:
                                headers.append(line)
                        headers += ['Host: ' + p.netloc, 'Connection: close']
                        remote.write((f'{method} {path} {version}\r\n' + '\r\n'.join(headers) + '\r\n\r\n').encode('iso-8859-1'))
                        await remote.drain()
                    await writer.drain()

                    async def pipe(src, dst):
                        while chunk := await src.read(65536):
                            dst.write(chunk)
                            await dst.drain()

                    pumps = [asyncio.create_task(pipe(reader, remote)), asyncio.create_task(pipe(upstream, writer))]
                    await asyncio.wait(pumps, return_when=asyncio.FIRST_COMPLETED)
        except (ValueError, OSError, TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            if remote is None:
                writer.write(b'HTTP/1.1 403 Forbidden\r\nConnection: close\r\nContent-Length: 0\r\n\r\n')
        finally:
            for pump in pumps:
                pump.cancel()
            await asyncio.gather(*pumps, return_exceptions=True)
            if remote:
                remote.close()
            writer.close()
            self.tasks.discard(task)
