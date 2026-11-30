"""Connect to the verified public IP while retaining the endpoint's TLS identity."""
import ipaddress
import socket

import httpx


def allowed_address(value):
    ip = ipaddress.ip_address(value)
    return (ip.is_global and not ip.is_multicast and
            (ip.version == 4 or (ip in ipaddress.ip_network("2000::/3")
             and not ip.sixtofour and not ip.teredo)))


def check_target(url):
    target = httpx.URL(url)
    if target.scheme != "https" or target.port not in (None, 443) or not target.host:
        raise ValueError("访客版需要公网 HTTPS 接口（443 端口）。")
    try:
        addresses = socket.getaddrinfo(target.host, 443, type=socket.SOCK_STREAM)
    except OSError:
        raise ValueError("无法解析产品的公网域名。") from None
    if not addresses or not all(allowed_address(item[4][0]) for item in addresses):
        raise ValueError("访客版只能连接公网 HTTPS 产品；本机服务可在本地版测试。")
    return addresses[0][4][0]


class PublicTransport(httpx.HTTPTransport):
    def handle_request(self, request):
        address = check_target(request.url)
        # Disable connection reuse across different TLS names sharing an IP.
        request.headers["Connection"] = "close"
        request.extensions["sni_hostname"] = request.url.raw_host.decode("ascii")
        request.url = request.url.copy_with(host=address)
        return super().handle_request(request)
