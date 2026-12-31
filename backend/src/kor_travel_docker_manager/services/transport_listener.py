"""호스트 네트워크에서 인증 전에 수신 소켓과 승인된 프로세스를 대조한다."""

import os
import re
import subprocess
from ipaddress import IPv4Network
from pathlib import Path


def listener_inode(port):
    allowed = {
        12304: {"0100007F"},
        12302: {"00000000", "0100007F"},
        12301: {"00000000", "0100007F"},
        12311: {"00000000"},
    }
    matches = []
    for name in ("tcp", "tcp6"):
        for line in (Path("/proc/net") / name).read_text().splitlines()[1:]:
            fields = line.split()
            address, number = fields[1].split(":")
            if fields[3] == "0A" and int(number, 16) == port:
                matches.append((address, fields[9]))
    ((address, inode),) = matches
    if address not in allowed[port] or int(inode) <= 0:
        raise ValueError("listener")
    return "socket:[" + inode + "]"


def local_prefix():
    return ["/usr/bin/docker", "--host", "unix:///var/run/docker.sock"]


def local_environment():
    return {
        "PATH": "/usr/bin:/bin",
        "HOME": "/nonexistent",
        "DOCKER_CONFIG": "/nonexistent/.docker",
    }


def listener_command(cid, *args):
    if not re.fullmatch("[a-f0-9]{64}", cid):
        raise ValueError("identity")
    result = subprocess.run(
        [*local_prefix(), args[0], cid, *args[1:]],
        capture_output=True,
        stdin=subprocess.DEVNULL,
        timeout=15,
        env=local_environment(),
    )
    if result.returncode:
        raise ValueError("inspection")
    return result.stdout


def listener_owned(cid, port):
    target = listener_inode(port)
    header, *pids = listener_command(cid, "top", "-eo", "pid").decode().split()
    if header != "PID" or not all(pid.isdecimal() and int(pid) > 1 for pid in pids):
        raise ValueError("process")
    for pid in pids:
        for link in (Path("/proc") / pid / "fd").iterdir():
            try:
                owned = os.readlink(link) == target
            except FileNotFoundError:
                continue
            if owned and listener_inode(port) == target:
                return
    raise ValueError("owner")


def listener_access(values):
    if values["TRANSPORT_PUBLIC_API_PORT"] != "12301":
        raise ValueError("port")
    rules = {}
    for role in ("export", "mcp"):
        value = values.get("TRANSPORT_" + role.upper() + "_CONSUMER_CIDR", "")
        if value or role == "export":
            if not IPv4Network(value, strict=False).prefixlen:
                raise ValueError("access")
        rules["/etc/nginx/transport-" + role + "-allow.conf"] = (
            "allow " + value + ";\n" if value else ""
        ) + "deny all;"
    return rules


def listener_gateway(cid, template, values):
    listener_owned(cid, 12301)
    expected = listener_access(values)
    expected["/etc/nginx/conf.d/default.conf"] = (
        template.decode().replace("${TRANSPORT_PUBLIC_API_PORT}", "12301").strip()
    )
    dump = listener_command(cid, "exec", "nginx", "-T").decode()
    for path, body in expected.items():
        _, block = dump.split("# configuration file " + path + ":\n")
        if block.split("\n# configuration file ", 1)[0].strip() != body:
            raise ValueError("gateway")
