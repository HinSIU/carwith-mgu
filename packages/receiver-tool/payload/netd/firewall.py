"""Scoped nftables egress lease for one CarWith session."""

import ipaddress
import re
import subprocess
import uuid

from common.carlife_protocol import CARLIFE_PORTS

INTERFACE_RE = re.compile(r"^(?:wlan[0-9]+|wlan_bridge|p2p-[a-z0-9_-]{1,20})$")
SESSION_RE = re.compile(r"^[a-f0-9]{8,20}$")


class FirewallError(RuntimeError):
    """A firewall transaction could not be applied."""


class SubprocessRunner:
    def run(self, args, stdin=None, timeout=5):
        try:
            result = subprocess.run(
                args,
                input=stdin,
                encoding="utf-8",
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=timeout,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise FirewallError("nft command failed: " + str(exc)) from None
        return result.returncode, result.stdout, result.stderr


def _validate_ports(ports):
    result = []
    for port in ports:
        if not isinstance(port, int) or isinstance(port, bool) or port < 1 or port > 65535:
            raise FirewallError("invalid TCP port")
        result.append(port)
    if not result:
        raise FirewallError("ports must not be empty")
    return tuple(sorted(set(result)))


def build_lease_transaction(interface, local_ip, peer_ip, uid, session, timeout=45, ports=CARLIFE_PORTS):
    if not isinstance(interface, str) or not INTERFACE_RE.fullmatch(interface):
        raise FirewallError("invalid interface")
    if not isinstance(session, str) or not SESSION_RE.fullmatch(session):
        raise FirewallError("invalid session id")
    try:
        local = ipaddress.IPv4Address(str(local_ip))
        peer = ipaddress.IPv4Address(str(peer_ip))
    except (ValueError, ipaddress.AddressValueError):
        raise FirewallError("invalid IPv4 address") from None
    if (
        local.is_multicast
        or local.is_unspecified
        or local.is_loopback
        or peer.is_multicast
        or peer.is_unspecified
        or peer.is_loopback
        or peer == local
    ):
        raise FirewallError("invalid peer/local address")
    if not isinstance(uid, int) or isinstance(uid, bool) or uid < 1 or uid > 0xFFFFFFFF:
        raise FirewallError("invalid transport uid")
    if not isinstance(timeout, int) or isinstance(timeout, bool) or timeout < 1 or timeout > 3600:
        raise FirewallError("invalid lease timeout")
    ports = _validate_ports(ports)
    set_name = "carwith_" + session
    port_text = ", ".join(str(port) for port in ports)
    return (
        "add set ip filter {set_name} {{ type ipv4_addr; flags timeout; }}\n"
        "add element ip filter {set_name} {{ {peer} timeout {timeout}s }}\n"
        'insert rule ip filter output oifname "{interface}" meta skuid {uid} '
        "ip saddr {local} ip daddr @{set_name} tcp dport {{ {ports} }} "
        'ct state new accept comment "{set_name}"\n'
    ).format(
        set_name=set_name,
        peer=peer,
        timeout=timeout,
        interface=interface,
        uid=uid,
        local=local,
        ports=port_text,
    )


def parse_rule_handle(listing, session):
    if not isinstance(session, str) or not SESSION_RE.fullmatch(session):
        raise FirewallError("invalid session id")
    pattern = re.compile(
        r'comment "carwith_' + re.escape(session) + r'"\s+# handle (\d+)\s*$',
        re.M,
    )
    match = pattern.search(listing or "")
    return match.group(1) if match else None


class FirewallGuard:
    """Install and remove one bounded egress lease.

    The caller must keep the guard alive for the session and call close() on
    failure, cancellation and uninstall. Cleanup failure is reported to the
    caller instead of being silently ignored.
    """

    def __init__(
        self,
        interface,
        local_ip,
        peer_ip,
        uid,
        session=None,
        timeout=45,
        ports=CARLIFE_PORTS,
        runner=None,
    ):
        self.session = session or uuid.uuid4().hex[:12]
        self.interface = interface
        self.local_ip = local_ip
        self.peer_ip = peer_ip
        self.uid = uid
        self.timeout = timeout
        self.ports = tuple(ports)
        self.runner = runner or SubprocessRunner()
        self.set_name = "carwith_" + self.session
        self._transaction = build_lease_transaction(
            interface, local_ip, peer_ip, uid, self.session, timeout=timeout, ports=ports
        )
        self._attempted = False
        self.installed = False

    def install(self):
        self._attempted = True
        code, _out, err = self.runner.run(["nft", "-f", "-"], stdin=self._transaction)
        if code != 0:
            raise FirewallError("nft lease failed: " + (err.strip() or "exit " + str(code)))
        self.installed = True
        return True

    def close(self):
        if not self._attempted:
            return True
        code, listing, err = self.runner.run(["nft", "-a", "list", "chain", "ip", "filter", "output"])
        if code != 0:
            return False
        handle = parse_rule_handle(listing, self.session)
        ok = True
        if handle:
            code, _out, _err = self.runner.run(
                ["nft", "delete", "rule", "ip", "filter", "output", "handle", handle]
            )
            if code != 0:
                ok = False
        code, out, err = self.runner.run(["nft", "delete", "set", "ip", "filter", self.set_name])
        if code != 0 and not re.search(r"(No such file|does not exist|not found|Could not process rule)", out + err, re.I):
            ok = False
        if ok:
            self.installed = False
            self._attempted = False
        return ok
