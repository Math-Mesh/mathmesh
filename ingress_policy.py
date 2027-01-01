"""One optional HTTPS authority for a coordinator behind private authenticated ingress."""

from ipaddress import IPv4Address, IPv6Address
import re

HEALTH_AUTHORITY = "127.0.0.1:8080"


def _authority(value):
    """Parse a bare ASCII Host value. Reject ambiguous spellings before normalization."""
    if not value or len(value) > 259 or not value.isascii():
        raise ValueError
    if value.startswith("["):
        literal, end, suffix = value[1:].partition("]")
        if not end or "%" in literal or (suffix and not suffix.startswith(":")):
            raise ValueError
        host = f"[{IPv6Address(literal).compressed}]"
        port = suffix[1:] if suffix else None
    else:
        name, colon, digits = value.partition(":")
        port = digits if colon else None
        host = name.lower()
        labels = host.split(".")
        if len(host) > 253 or any(
            not re.fullmatch(r"[a-z0-9-]{1,63}", label)
            or label.startswith("-")
            or label.endswith("-")
            for label in labels
        ):
            raise ValueError
        # Numeric final labels can be interpreted as alternate IPv4 forms by clients.
        if re.fullmatch(r"[0-9]+|0x[0-9a-f]*", labels[-1]):
            host = str(IPv4Address(host))
    if port is None or port == "443":
        return host
    if not re.fullmatch(r"[1-9][0-9]{0,4}", port) or int(port) > 65535:
        raise ValueError
    return f"{host}:{port}"


def _https_authority(value):
    if value[:8].lower() != "https://" or not value.isascii():
        raise ValueError
    return _authority(value[8:])


def ingress_settings(environ):
    """Return the advertised coordinator URL and the optional strict authority."""
    flag = environ.get("MATHMESH_STRICT_ORIGIN", "0")
    if flag == "0":
        return environ.get("MATHMESH_URL", "http://localhost:8080").rstrip("/"), None
    if flag != "1":
        raise RuntimeError("MATHMESH_STRICT_ORIGIN must be 0 or 1")
    try:
        authority = _https_authority(environ.get("MATHMESH_URL", "").removesuffix("/"))
        if authority == HEALTH_AUTHORITY:
            raise ValueError
    except ValueError:
        raise RuntimeError(
            "Strict ingress requires an explicit HTTPS origin in MATHMESH_URL"
        ) from None
    return "https://" + authority, authority


def permits_request(scope, authority):
    """Check raw ASGI headers before using the framework URL or reading a body."""
    if authority is None:
        return True
    hosts = []
    origins = []
    for name, value in scope["headers"]:
        if name.lower() == b"host":
            hosts.append(value)
        elif name.lower() == b"origin":
            origins.append(value)
    if len(hosts) != 1 or len(origins) > 1:
        return False
    if hosts[0] == HEALTH_AUTHORITY.encode("ascii"):
        peer = scope.get("client")
        return bool(
            peer
            and peer[0] == "127.0.0.1"
            and not origins
            and scope["method"] == "GET"
            and scope["path"] == "/health"
            and scope.get("raw_path", b"/health") == b"/health"
            and not scope.get("query_string")
        )
    try:
        return _authority(hosts[0].decode("ascii")) == authority and (
            not origins or _https_authority(origins[0].decode("ascii")) == authority
        )
    except ValueError:
        return False
