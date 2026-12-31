"""Shared MCP authority/URL policy; standard library only (also used by deployment tools)."""
import ipaddress
import re
from urllib.parse import urlsplit


class HubError(ValueError):pass


# Exact HTTP authorities, never wildcard, URL, credentials or forwarded headers.
_LOOPBACK = ('localhost', '127.0.0.1', '[::1]')


def mcp_authority(value):
    if not isinstance(value,str) or not 1<=len(value)<=259 or not value.isascii():
        raise HubError('Invalid MCP Host; use hostname[:port] or [IPv6][:port].')
    value=value.lower()
    match=re.fullmatch(r'(\[[0-9a-f:]+\]|[a-z0-9.-]+)(?::([0-9]{1,5}))?',value)
    if not match:raise HubError('Invalid MCP Host; use hostname[:port] or [IPv6][:port].')
    host,port=match.groups()
    if host.startswith('['):
        try:ipaddress.IPv6Address(host[1:-1])
        except ValueError:raise HubError('Invalid MCP IPv6 Host.') from None
    elif len(host)>253 or any(not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?',label) for label in host.split('.')):
        raise HubError('Invalid MCP hostname.')
    if port is not None and not (1<=int(port)<=65535 and port==str(int(port))):
        raise HubError('Invalid MCP port.')
    return value


def mcp_hosts(value):
    if not isinstance(value,str) or len(value)>4096:raise HubError('Invalid MCP Host allowlist.')
    if not value.strip():return ()
    items=tuple(dict.fromkeys(mcp_authority(x.strip()) for x in value.split(',')))
    if len(items)>16:raise HubError('Use at most 16 MCP Hosts.')
    return items


def mcp_host_allowed(value, allowed):
    try:authority=mcp_authority(value)
    except HubError:return False
    return authority in allowed or any(authority==h or authority.startswith(h+':') for h in _LOOPBACK)


def mcp_sdk_hosts(allowed):
    return list(dict.fromkeys([h for base in _LOOPBACK for h in (base,base+':*')]+list(allowed)))


def mcp_url(value):
    if not isinstance(value,str) or any(ord(c)<=32 or ord(c)>=127 or c=='\\' for c in value):
        raise HubError('Use a verified HTTPS /mcp URL or loopback HTTP.')
    try:
        u=urlsplit(value)
        mcp_authority(u.netloc)
        if (u.scheme not in ('http','https') or u.path!='/mcp' or '?' in value or '#' in value
            or (u.scheme=='http' and u.hostname not in ('localhost','127.0.0.1','::1'))):raise ValueError
    except (ValueError,HubError):raise HubError('Use a verified HTTPS /mcp URL or loopback HTTP.') from None
    return value
