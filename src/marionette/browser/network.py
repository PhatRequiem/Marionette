"""A short-lived HTTPS tunnel for a single Chromium process. No traffic logging."""
from contextlib import contextmanager
import ipaddress
import re
import select
import socket
import socketserver
import threading
from urllib.parse import urlsplit


def public_name(host):
    return bool(host and len(host) <= 253 and re.fullmatch(
        r'(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}', host)
        and not host.endswith(('.localhost', '.local', '.internal', '.home.arpa', '.onion')))


def valid_url(url):
    if not isinstance(url, str) or len(url) > 1500 or re.search(r'[\s\x00-\x1f\x7f\\]', url):
        return False
    try:
        parts = urlsplit(url)
        host = parts.hostname
        return (parts.scheme == 'https' and public_name(host)
                and parts.netloc.lower() in (host, host + ':443'))
    except ValueError:
        return False


def dial(host):
    # Check every candidate and connect directly to that numeric address.
    if not public_name(host):
        raise ValueError
    answers = socket.getaddrinfo(host + '.', 443, type=socket.SOCK_STREAM)
    for *_, endpoint in answers:
        ip = ipaddress.ip_address(endpoint[0])
        if (not ip.is_global or ip.is_multicast or ip.is_reserved
                or (ip.version == 6 and (ip.ipv4_mapped or ip.sixtofour or ip.teredo))):
            raise ValueError
    for family, kind, proto, _, endpoint in sorted(answers, key=lambda a: a[0] != socket.AF_INET):
        sock = socket.socket(family, kind, proto)
        try:
            sock.settimeout(5)
            sock.connect(endpoint)
            return sock
        except OSError:
            sock.close()
    raise OSError('No public address available')


class Tunnel(socketserver.StreamRequestHandler):
    timeout = 6

    def handle(self):
        try:
            match = re.fullmatch(rb'CONNECT ([a-zA-Z0-9.-]+):443 HTTP/1\.[01]\r\n',
                                 self.rfile.readline(512))
            if not match:
                raise ValueError
            for _ in range(40):
                if self.rfile.readline(4096) == b'\r\n':
                    break
            else:
                raise ValueError
            remote = dial(match[1].decode('ascii').lower())
        except (OSError, ValueError):
            self.wfile.write(b'HTTP/1.1 403 Forbidden\r\nConnection: close\r\n\r\n')
            return
        with remote:
            self.wfile.write(b'HTTP/1.1 200 Connection Established\r\n\r\n')
            peers = {self.connection: remote, remote: self.connection}
            while ready := select.select(list(peers), [], [], 10)[0]:
                for source in ready:
                    data = source.recv(65536)
                    if not data:
                        return
                    peers[source].sendall(data)


class Proxy(socketserver.ThreadingTCPServer):
    daemon_threads = True
    request_queue_size = 32

    def handle_error(self, request, client_address):
        # Closed tabs and cancelled loads routinely interrupt active streams.
        pass


@contextmanager
def public_proxy():
    with Proxy(('127.0.0.1', 0), Tunnel) as server:
        thread = threading.Thread(target=server.serve_forever, args=(0.1,), daemon=True)
        thread.start()
        try:
            yield 'http://127.0.0.1:' + str(server.server_address[1])
        finally:
            server.shutdown()
            thread.join()
