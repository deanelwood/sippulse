#!/usr/bin/env python3
"""SIPPulse: send SIP OPTIONS and emit JSON results."""

from __future__ import annotations

import argparse
import json
import socket
import ssl
import sys
import time
import uuid
from dataclasses import dataclass
from typing import Optional


DEFAULT_TIMEOUT_MS = 2000


@dataclass
class ProbeResult:
    target: str
    transport: str
    response_code: Optional[int]
    response_reason: Optional[str]
    response_time_ms: Optional[float]
    success: bool
    error: Optional[str]
    timeout_layer: Optional[str]

    def to_json(self, pretty: bool = False) -> str:
        payload = {
            "target": self.target,
            "transport": self.transport,
            "response_code": self.response_code,
            "response_reason": self.response_reason,
            "response_time_ms": self.response_time_ms,
            "success": self.success,
            "error": self.error,
            "timeout_layer": self.timeout_layer,
        }
        if pretty:
            return json.dumps(payload, indent=2)
        return json.dumps(payload)


class ProbeTimeout(Exception):
    """Timeout with layer context: network, application, or unknown."""

    def __init__(self, layer: str):
        super().__init__(f"timeout_{layer}")
        self.layer = layer


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Send a SIP OPTIONS probe and return a JSON result."
    )
    parser.add_argument("--host", required=True, help="Destination host or IP.")
    parser.add_argument(
        "--transport",
        required=True,
        choices=["udp", "tcp", "tls"],
        help="Transport: udp, tcp, or tls.",
    )
    parser.add_argument("--port", type=int, help="Destination port.")
    parser.add_argument(
        "--from-uri",
        default="sip:probe@localhost",
        help="SIP URI for From and Contact headers.",
    )
    parser.add_argument(
        "--to-uri",
        help="SIP URI for To header (default: sip:<host>).",
    )
    parser.add_argument(
        "--timeout-ms",
        type=int,
        default=DEFAULT_TIMEOUT_MS,
        help=f"Timeout in milliseconds (default: {DEFAULT_TIMEOUT_MS}).",
    )
    parser.add_argument(
        "-insecure",
        "--insecure",
        action="store_true",
        help="TLS only: disable certificate and hostname verification.",
    )
    return parser.parse_args()


def default_port(transport: str) -> int:
    return 5061 if transport == "tls" else 5060


def gen_token(prefix: str) -> str:
    return f"{prefix}{uuid.uuid4().hex[:12]}"


def build_options_request(
    host: str,
    port: int,
    transport: str,
    from_uri: str,
    to_uri: str,
    local_ip: str,
    local_port: int,
) -> bytes:
    via_transport = "TLS" if transport == "tls" else transport.upper()
    branch = gen_token("z9hG4bK-")
    from_tag = gen_token("tag-")
    call_id = f"{uuid.uuid4().hex}@sippulse.local"
    cseq = 1
    request_uri = to_uri

    lines = [
        f"OPTIONS {request_uri} SIP/2.0",
        f"Via: SIP/2.0/{via_transport} {local_ip}:{local_port};branch={branch}",
        "Max-Forwards: 70",
        f"From: <{from_uri}>;tag={from_tag}",
        f"To: <{to_uri}>",
        f"Call-ID: {call_id}",
        f"CSeq: {cseq} OPTIONS",
        f"Contact: <{from_uri}>",
        f"User-Agent: SIPPulse/0.1",
        f"Content-Length: 0",
        "",
        "",
    ]
    return "\r\n".join(lines).encode("utf-8")


def parse_status_line(response_data: bytes) -> tuple[Optional[int], Optional[str]]:
    text = response_data.decode("utf-8", errors="replace")
    lines = text.splitlines()
    for line in lines:
        line = line.strip()
        if not line.startswith("SIP/2.0"):
            continue
        parts = line.split(" ", 2)
        if len(parts) < 2:
            return None, None
        try:
            code = int(parts[1])
        except ValueError:
            return None, None
        reason = parts[2].strip() if len(parts) > 2 else ""
        return code, reason
    return None, None


def recv_first_response_line(
    sock: socket.socket, timeout_seconds: float, max_bytes: int = 8192
) -> bytes:
    sock.settimeout(timeout_seconds)
    data = b""
    while len(data) < max_bytes:
        chunk = sock.recv(1024)
        if not chunk:
            break
        data += chunk
        if b"\r\n" in data or b"\n" in data:
            break
    return data


def probe_udp(
    host: str,
    port: int,
    timeout_seconds: float,
    request_builder,
) -> tuple[bytes, float]:
    addrinfos = socket.getaddrinfo(host, port, type=socket.SOCK_DGRAM)
    last_error: Optional[Exception] = None
    for family, socktype, proto, _canonname, sockaddr in addrinfos:
        sock = socket.socket(family, socktype, proto)
        try:
            sock.settimeout(timeout_seconds)
            sock.connect(sockaddr)
            local_ip, local_port = sock.getsockname()[:2]
            request_data = request_builder(local_ip, local_port)
            start = time.perf_counter()
            sock.send(request_data)
            response_data = sock.recv(8192)
            elapsed_ms = (time.perf_counter() - start) * 1000.0
            return response_data, elapsed_ms
        except socket.timeout as exc:
            raise ProbeTimeout("unknown") from exc
        except Exception as exc:  # noqa: BLE001
            last_error = exc
        finally:
            sock.close()
    if isinstance(last_error, OSError):
        raise last_error
    if last_error is not None:
        raise RuntimeError(str(last_error))
    raise RuntimeError("udp probe failed")


def probe_tcp(
    host: str,
    port: int,
    timeout_seconds: float,
    request_builder,
) -> tuple[bytes, float]:
    try:
        sock = socket.create_connection((host, port), timeout=timeout_seconds)
    except socket.timeout as exc:
        raise ProbeTimeout("network") from exc

    with sock:
        local_ip, local_port = sock.getsockname()[:2]
        request_data = request_builder(local_ip, local_port)
        start = time.perf_counter()
        try:
            sock.sendall(request_data)
            response_data = recv_first_response_line(sock, timeout_seconds)
        except socket.timeout as exc:
            raise ProbeTimeout("application") from exc
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        return response_data, elapsed_ms


def probe_tls(
    host: str,
    port: int,
    timeout_seconds: float,
    request_builder,
    insecure: bool,
) -> tuple[bytes, float]:
    context = ssl.create_default_context()
    if insecure:
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE

    try:
        raw_sock = socket.create_connection((host, port), timeout=timeout_seconds)
    except socket.timeout as exc:
        raise ProbeTimeout("network") from exc

    with raw_sock:
        raw_sock.settimeout(timeout_seconds)
        try:
            tls_sock = context.wrap_socket(
                raw_sock, server_hostname=host if not insecure else None
            )
        except socket.timeout as exc:
            raise ProbeTimeout("network") from exc

        with tls_sock as sock:
            local_ip, local_port = sock.getsockname()[:2]
            request_data = request_builder(local_ip, local_port)
            start = time.perf_counter()
            try:
                sock.sendall(request_data)
                response_data = recv_first_response_line(sock, timeout_seconds)
            except socket.timeout as exc:
                raise ProbeTimeout("application") from exc
            elapsed_ms = (time.perf_counter() - start) * 1000.0
            return response_data, elapsed_ms


def run_probe(args: argparse.Namespace) -> ProbeResult:
    transport = args.transport
    port = args.port if args.port is not None else default_port(transport)
    timeout_ms = max(1, args.timeout_ms)
    timeout_seconds = timeout_ms / 1000.0
    to_uri = args.to_uri if args.to_uri else f"sip:{args.host}"
    target = f"{args.host}:{port}"

    def request_builder(local_ip: str, local_port: int) -> bytes:
        return build_options_request(
            host=args.host,
            port=port,
            transport=transport,
            from_uri=args.from_uri,
            to_uri=to_uri,
            local_ip=local_ip,
            local_port=local_port,
        )

    try:
        if transport == "udp":
            response_data, elapsed_ms = probe_udp(
                args.host, port, timeout_seconds, request_builder
            )
        elif transport == "tcp":
            response_data, elapsed_ms = probe_tcp(
                args.host, port, timeout_seconds, request_builder
            )
        else:
            response_data, elapsed_ms = probe_tls(
                args.host, port, timeout_seconds, request_builder, args.insecure
            )
        code, reason = parse_status_line(response_data)
        if code is None:
            return ProbeResult(
                target=target,
                transport=transport,
                response_code=None,
                response_reason=None,
                response_time_ms=round(elapsed_ms, 3),
                success=False,
                error="invalid_sip_response",
                timeout_layer=None,
            )
        return ProbeResult(
            target=target,
            transport=transport,
            response_code=code,
            response_reason=reason,
            response_time_ms=round(elapsed_ms, 3),
            success=True,
            error=None,
            timeout_layer=None,
        )
    except ProbeTimeout as exc:
        return ProbeResult(
            target=target,
            transport=transport,
            response_code=None,
            response_reason=None,
            response_time_ms=None,
            success=False,
            error=f"timeout_{exc.layer}",
            timeout_layer=exc.layer,
        )
    except ssl.SSLError as exc:
        return ProbeResult(
            target=target,
            transport=transport,
            response_code=None,
            response_reason=None,
            response_time_ms=None,
            success=False,
            error=f"tls_error: {exc}",
            timeout_layer=None,
        )
    except OSError as exc:
        return ProbeResult(
            target=target,
            transport=transport,
            response_code=None,
            response_reason=None,
            response_time_ms=None,
            success=False,
            error=f"network_error: {exc}",
            timeout_layer=None,
        )
    except Exception as exc:  # noqa: BLE001
        return ProbeResult(
            target=target,
            transport=transport,
            response_code=None,
            response_reason=None,
            response_time_ms=None,
            success=False,
            error=f"error: {exc}",
            timeout_layer=None,
        )


def main() -> int:
    args = parse_args()
    result = run_probe(args)
    print(result.to_json(pretty=sys.stdout.isatty()))
    return 0 if result.success else 1


if __name__ == "__main__":
    raise SystemExit(main())
