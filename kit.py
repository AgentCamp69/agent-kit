#!/usr/bin/env python3
"""kit - a terminal toolbox with an animated mascot. Standard library only.

Add a tool: write a function, decorate it with @tool(...), print to stdout.
The full-screen UI runs each tool as a child process of this same file.
"""
import base64, binascii, colorsys, concurrent.futures as cf, datetime as dt, difflib
import atexit, hashlib, http.client, ipaddress, json, math, os, random, re, secrets
import shlex
import queue, select, shutil, signal, socket, ssl, string, struct, subprocess, sys, tempfile, textwrap, threading, time
import unicodedata, urllib.error, urllib.parse, urllib.request, uuid

CHILD = os.environ.get("KIT_CHILD") == "1"
WIN = os.name == "nt"
NO_WINDOW = subprocess.CREATE_NO_WINDOW if WIN else 0
COLOR = (CHILD or sys.stdout.isatty()) and "NO_COLOR" not in os.environ
UA = {"User-Agent": "kit/1.0"}

ORANGE, CREAM, DIM, FAINT = (215, 119, 87), (240, 232, 220), (140, 136, 145), (72, 70, 82)
GREEN, RED, YELLOW, BLUE = (126, 200, 130), (240, 100, 100), (240, 200, 100), (110, 175, 245)
PURPLE, PINK, CYAN = (180, 140, 250), (245, 130, 180), (100, 215, 220)
CATS = {"Network": CYAN, "Websites": BLUE, "Dev": PURPLE, "Your PC": YELLOW, "GitHub": (90, 225, 115),
        "Minecraft": GREEN, "Fun": PINK}


# ───────────────────────────── text helpers ─────────────────────────────
def fg(c, s, bold=False):
    if not COLOR:
        return str(s)
    return f"\x1b[{'1;' if bold else ''}38;2;{c[0]};{c[1]};{c[2]}m{s}\x1b[0m"


def bg(c, s):
    return f"\x1b[48;2;{c[0]};{c[1]};{c[2]}m{s}\x1b[0m" if COLOR else str(s)


def mix(a, b, t):
    t = max(0.0, min(1.0, t))
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def clean(s):
    """Drop control characters so remote text can't drive the terminal."""
    return "".join(ch for ch in str(s) if ch == "\t" or unicodedata.category(ch) not in ("Cc", "Cf"))


SGR = re.compile(r"\x1b\[[0-9;]*m")


def cw(ch):
    if unicodedata.combining(ch) or ch in "\u200d\ufe0f":
        return 0
    return 2 if unicodedata.east_asian_width(ch) in "WF" else 1


def vis(s):
    return sum(cw(ch) for ch in SGR.sub("", s))


def wrap(s, width):
    """Wrap to width columns, carrying colours over to the next line."""
    lines, cur, used, state, i = [], "", 0, "", 0
    s = s.replace("\t", "    ")
    while i < len(s):
        m = SGR.match(s, i)
        if m:
            state = "" if m.group() == "\x1b[0m" else state + m.group()
            cur += m.group()
            i = m.end()
            continue
        w = cw(s[i])
        if used + w > width:
            lines.append(cur + "\x1b[0m")
            cur, used = state, 0
        cur += s[i]
        used += w
        i += 1
    return lines + [cur + ("\x1b[0m" if state else "")]


def fit(s, width):
    """Cut or pad to exactly width columns."""
    if width <= 0:
        return ""
    s = wrap(s, width)[0]
    return s + " " * (width - vis(s))


def columns():
    return max(40, shutil.get_terminal_size((90, 24)).columns)


class Fail(Exception):
    pass


def say(s=""):
    print(s, flush=True)


def head(s):
    say(fg(ORANGE, "▌ ", True) + fg(CREAM, clean(s), True))


def kv(k, v, c=CREAM, w=14):
    v = clean(v)
    # Only wrap for people; piped output keeps one value per line.
    rows = textwrap.wrap(v, max(20, columns() - w - 3), break_long_words=False, break_on_hyphens=False) if COLOR else [v]
    for i, row in enumerate(rows or [""]):
        say("  " + fg(DIM, ("" if i else k).ljust(w)) + fg(c, row))


def bar(frac, width, c):
    n = max(0, min(width, round(frac * width)))
    return fg(c, "█" * n) + fg(FAINT, "░" * (width - n))


def size(n):
    for u in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or u == "TB":
            return f"{n:.0f} {u}" if u == "B" else f"{n:.1f} {u}"
        n /= 1024


def when(d):
    return stamp(d.astimezone(), "%a %b %-d %Y, %-I:%M:%S %p")


def ago(secs):
    a = abs(secs)
    for n, u in ((31557600, "year"), (86400, "day"), (3600, "hour"), (60, "minute")):
        if a >= n:
            v = a / n
            t = f"{v:.1f}" if u == "year" else f"{int(v)}"
            break
    else:
        t, u = str(int(a)), "second"
    t += f" {u}" + ("" if t in ("1", "1.0") else "s")
    return f"in {t}" if secs > 0 else f"{t} ago"


# ───────────────────────────── tool registry ─────────────────────────────
TOOLS = {}


class Tool:
    def __init__(self, fn, name, cat, desc, args, alias, interactive):
        self.fn, self.name, self.cat, self.desc = fn, name, cat, desc
        self.args, self.alias, self.interactive = args, alias, interactive


def tool(name, cat, desc, *args, alias=(), interactive=False):
    """args are (label, default); a default of None means required."""
    def deco(fn):
        TOOLS[name] = Tool(fn, name, cat, desc, args, alias, interactive)
        return fn
    return deco


def host_of(s):
    s = s.strip()
    if "://" in s:
        s = urllib.parse.urlsplit(s).hostname or ""
    s = s.split("/")[0].strip("[]").rstrip(".")
    try:
        return str(ipaddress.ip_address(s))
    except ValueError:
        pass
    s = s.split(":")[0]
    try:
        s = s.encode("idna").decode().lower()
    except UnicodeError:
        raise Fail("That doesn't look like a valid host name.")
    if not re.fullmatch(r"[a-z0-9_]([a-z0-9_.-]*[a-z0-9_])?", s):
        raise Fail("That doesn't look like a valid host name.")
    return s


def url_of(s):
    s = s.strip()
    if "://" not in s:
        s = "https://" + s
    p = urllib.parse.urlsplit(s)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise Fail("Only http and https addresses work here.")
    return urllib.parse.quote(s, safe=":/?#[]@!$&'()*+,;=%~")


def number(s, what, lo, hi):
    try:
        n = int(s)
    except ValueError:
        raise Fail(f"{what} must be a number.")
    if not lo <= n <= hi:
        raise Fail(f"{what} must be between {lo} and {hi}.")
    return n


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def fetch(url, follow=True, timeout=10):
    """Return (status, headers, response); HTTP error codes are results, not errors."""
    op = urllib.request.build_opener(*(() if follow else (NoRedirect,)))
    try:
        r = op.open(urllib.request.Request(url, headers=UA), timeout=timeout)
    except urllib.error.HTTPError as e:
        r = e
    return r.status, r.headers, r


# ───────────────────────────── the operating system ─────────────────────────────
# Everything that differs between Windows and Linux lives here. Linux reads /proc
# directly, so it works the same on every distro without extra packages.
def stamp(d, fmt):
    """strftime where %-d and friends (no leading zero) also work on Windows."""
    return d.strftime(fmt.replace("%-", "%#") if WIN else fmt)


def clock():
    return stamp(dt.datetime.now(), "%-I:%M:%S %p")


def folder_for(kind):
    """Where kit keeps its own files: kind is 'data' or 'config'."""
    var, win, nix = {"data": ("XDG_DATA_HOME", "LOCALAPPDATA", "~/.local/share"),
                     "config": ("XDG_CONFIG_HOME", "APPDATA", "~/.config")}[kind]
    base = os.environ.get(var) or (WIN and os.environ.get(win)) or os.path.expanduser(nix)
    return os.path.join(base, "kit")


def run(cmd, **kw):
    """Run a helper program quietly; None if it isn't installed."""
    try:
        return subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              encoding="utf-8", errors="replace", creationflags=NO_WINDOW, **kw)
    except (FileNotFoundError, PermissionError):
        return None


def powershell(script, **env):
    """Run a fixed script and return its JSON as a list. Values go in through env, never into the script."""
    r = run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command",
             "[Console]::OutputEncoding=[Text.Encoding]::UTF8; $ProgressPreference='SilentlyContinue'; " + script],
            env={**os.environ, **env})
    try:
        out = json.loads(r.stdout) if r and r.stdout.strip() else []
    except ValueError:
        return []
    return out if isinstance(out, list) else [out]


def slurp(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


if WIN:
    import ctypes
    from ctypes import wintypes as wt
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    iphlp = ctypes.WinDLL("iphlpapi")
    ntdll = ctypes.WinDLL("ntdll")

    class ProcEntry(ctypes.Structure):
        _fields_ = [("size", wt.DWORD), ("usage", wt.DWORD), ("pid", wt.DWORD), ("heap", ctypes.c_size_t),
                    ("module", wt.DWORD), ("threads", wt.DWORD), ("parent", wt.DWORD), ("pri", wt.LONG),
                    ("flags", wt.DWORD), ("exe", wt.WCHAR * 260)]

    class ProcMem(ctypes.Structure):
        _fields_ = [("cb", wt.DWORD), ("faults", wt.DWORD)] + [(f"f{i}", ctypes.c_size_t) for i in range(8)] + [("private", ctypes.c_size_t)]

    class MemStatus(ctypes.Structure):
        _fields_ = [("cb", wt.DWORD), ("load", wt.DWORD)] + [(n, ctypes.c_uint64) for n in ("total", "avail", "ptotal", "pavail", "vt", "va", "x")]

    class CpuPerf(ctypes.Structure):
        _fields_ = [("idle", ctypes.c_int64), ("kernel", ctypes.c_int64), ("user", ctypes.c_int64),
                    ("dpc", ctypes.c_int64), ("irq", ctypes.c_int64), ("n", wt.ULONG)]

    class IpOpts(ctypes.Structure):
        _fields_ = [("ttl", ctypes.c_ubyte), ("tos", ctypes.c_ubyte), ("flags", ctypes.c_ubyte),
                    ("size", ctypes.c_ubyte), ("data", ctypes.c_void_p)]

    class EchoReply(ctypes.Structure):
        _fields_ = [("addr", ctypes.c_ubyte * 4), ("status", wt.ULONG), ("ms", wt.ULONG), ("size", wt.USHORT),
                    ("reserved", wt.USHORT), ("data", ctypes.c_void_p), ("opts", IpOpts)]

    class IpString(ctypes.Structure):
        pass
    IpString._fields_ = [("next", ctypes.POINTER(IpString)), ("ip", ctypes.c_char * 16), ("mask", ctypes.c_char * 16), ("ctx", wt.DWORD)]

    class NetParams(ctypes.Structure):
        _fields_ = [("host", ctypes.c_char * 132), ("domain", ctypes.c_char * 132), ("cur", ctypes.c_void_p), ("dns", IpString)]

    k32.CreateToolhelp32Snapshot.restype = k32.OpenProcess.restype = k32.GetStdHandle.restype = wt.HANDLE
    k32.CloseHandle.argtypes = [wt.HANDLE]
    k32.Process32FirstW.argtypes = k32.Process32NextW.argtypes = [wt.HANDLE, ctypes.POINTER(ProcEntry)]
    k32.GetProcessTimes.argtypes = [wt.HANDLE] + [ctypes.POINTER(ctypes.c_uint64)] * 4
    k32.K32GetProcessMemoryInfo.argtypes = [wt.HANDLE, ctypes.POINTER(ProcMem), wt.DWORD]
    k32.GetTickCount64.restype = ctypes.c_uint64
    k32.GetConsoleMode.argtypes = [wt.HANDLE, ctypes.POINTER(wt.DWORD)]
    k32.SetConsoleMode.argtypes = [wt.HANDLE, wt.DWORD]
    iphlp.IcmpCreateFile.restype = wt.HANDLE
    iphlp.IcmpCloseHandle.argtypes = [wt.HANDLE]
    iphlp.IcmpSendEcho.argtypes = [wt.HANDLE, wt.DWORD, ctypes.c_char_p, wt.WORD, ctypes.POINTER(IpOpts), ctypes.c_void_p, wt.DWORD, wt.DWORD]

    def console_mode(which, on=0, off=0):
        """Change console flags; returns (handle, old mode), or None if it isn't a console."""
        h, m = k32.GetStdHandle(which), wt.DWORD()
        if not k32.GetConsoleMode(h, ctypes.byref(m)):
            return None
        return (h, m.value) if k32.SetConsoleMode(h, m.value & ~off | on) else None


def dns_servers():
    found = []
    if WIN:
        size = wt.ULONG(0)
        iphlp.GetNetworkParams(None, ctypes.byref(size))
        buf = ctypes.create_string_buffer(max(size.value, ctypes.sizeof(NetParams)))
        if iphlp.GetNetworkParams(buf, ctypes.byref(size)) == 0:
            node = ctypes.cast(buf, ctypes.POINTER(NetParams)).contents.dns
            while True:
                found.append(node.ip.decode())
                if not node.next:
                    break
                node = node.next.contents
    else:
        found = re.findall(r"^\s*nameserver\s+(\S+)", slurp("/etc/resolv.conf"), re.M)
    return [x for x in found if x][:3] + ["1.1.1.1"]


KINDS = {"A": 1, "NS": 2, "CNAME": 5, "SOA": 6, "PTR": 12, "MX": 15, "TXT": 16, "AAAA": 28, "SRV": 33, "CAA": 257}


def dns_name(b, i):
    """Read a possibly compressed name; returns (name, next offset)."""
    out, end, hops = [], None, 0
    while True:
        n = b[i]
        if n >= 192:
            end, hops = end or i + 2, hops + 1
            if hops > 30:
                raise ValueError("DNS name loops")
            i = (n & 63) << 8 | b[i + 1]
        elif n:
            out.append(b[i + 1:i + 1 + n].decode("latin-1"))
            i += n + 1
        else:
            return ".".join(out) + ".", end or i + 1


def dns_parse(b):
    """Records from a reply, written the way dig +short shows them."""
    rows, i = [], 12
    qd, an = struct.unpack(">HH", b[4:8])
    for _ in range(qd):
        i = dns_name(b, i)[1] + 4
    for _ in range(an):
        i = dns_name(b, i)[1]
        kind, _, _, n = struct.unpack(">HHIH", b[i:i + 10])
        i, d = i + 10, b[i + 10:i + 10 + n]
        if kind == 1 and n == 4:
            rows.append(socket.inet_ntoa(d))
        elif kind == 28 and n == 16:
            rows.append(str(ipaddress.IPv6Address(d)))
        elif kind in (2, 5, 12):
            rows.append(dns_name(b, i)[0])
        elif kind == 15:
            rows.append(f"{struct.unpack('>H', d[:2])[0]} {dns_name(b, i + 2)[0]}")
        elif kind == 33:
            rows.append("{} {} {} ".format(*struct.unpack(">HHH", d[:6])) + dns_name(b, i + 6)[0])
        elif kind == 16:
            parts, j = [], 0
            while j < n:
                parts.append('"' + d[j + 1:j + 1 + d[j]].decode("utf-8", "replace").replace('"', '\\"') + '"')
                j += d[j] + 1
            rows.append(" ".join(parts))
        elif kind == 6:
            a, j = dns_name(b, i)
            c, j = dns_name(b, j)
            rows.append(f"{a} {c} " + " ".join(map(str, struct.unpack(">5I", b[j:j + 20]))))
        elif kind == 257:
            t = d[1]
            rows.append(f'{d[0]} {d[2:2 + t].decode("latin-1")} "{d[2 + t:].decode("latin-1")}"')
        i += n
    return rows


def dig(name, kind):
    """Look up DNS records without needing the dig program."""
    try:
        labels = [x.encode("ascii") for x in name.strip(".").split(".")]
    except UnicodeEncodeError:
        return []
    if any(not 0 < len(x) < 64 for x in labels):
        return []
    q = b"".join(bytes([len(x)]) + x for x in labels) + b"\0" + struct.pack(">HH", KINDS[kind], 1)
    for server in dns_servers() * 2:
        qid = secrets.token_bytes(2)
        msg = qid + b"\x01\0\0\x01\0\0\0\0\0\x01" + q + b"\0\0\x29\x04\xd0\0\0\0\0\0\0"
        try:
            v6 = ":" in server
            with socket.socket(socket.AF_INET6 if v6 else socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.settimeout(2)
                s.connect((server.split("%")[0], 53, 0, scope_id(server)) if v6 else (server, 53))
                s.send(msg)
                while True:
                    b = s.recv(4096)
                    if len(b) >= 12 and b[:2] == qid and b[2] & 128:
                        break
            if b[2] & 2:                    # cut short: ask again over TCP
                with socket.create_connection((server, 53), 3) as s, s.makefile("rb") as f:
                    s.sendall(struct.pack(">H", len(msg)) + msg)
                    b = f.read(struct.unpack(">H", f.read(2))[0])
            if b[3] & 15 in (0, 3):         # an answer, or "no such name"
                return dns_parse(b)
        except (OSError, ValueError, IndexError, struct.error):
            continue
    return []


def scope_id(addr):
    try:
        return socket.if_nametoindex(addr.split("%")[1]) if "%" in addr else 0
    except OSError:
        return 0


def ping_once(ip, ttl=64, wait=1.0):
    """One ping. Returns (address that answered, ms or None, whether it was the target)."""
    if WIN:
        if ":" in ip:
            return tcp_ping(ip, wait)
        h, opts = iphlp.IcmpCreateFile(), IpOpts(ttl, 0, 0, 0, None)
        buf, t0 = ctypes.create_string_buffer(ctypes.sizeof(EchoReply) + 64), time.perf_counter()
        n = iphlp.IcmpSendEcho(h, struct.unpack("=I", socket.inet_aton(ip))[0], b"kit-ping", 8, ctypes.byref(opts), buf, len(buf), int(wait * 1000))
        ms = (time.perf_counter() - t0) * 1000
        iphlp.IcmpCloseHandle(h)
        r = ctypes.cast(buf, ctypes.POINTER(EchoReply)).contents
        if not n or r.status not in (0, 11013):
            return None, None, False
        return ".".join(map(str, r.addr)), ms, r.status == 0
    r = run(["ping", "-c", "1", "-W", str(max(1, round(wait))), "-t", str(ttl), ip], env={**os.environ, "LC_ALL": "C"})
    if r is None or r.returncode and re.search("permi|not permitted|privil", r.stderr + r.stdout, re.I):
        return tcp_ping(ip, wait) if ttl == 64 else (None, None, False)
    m = re.search(r"time[=<]([\d.]+)", r.stdout)
    if m and not r.returncode:
        return ip, float(m[1]), True
    m = re.search(r"From (?:\S+ \()?([\da-fA-F.:]+?)\)?:? ", r.stdout)
    return (m[1] if m else None), None, False


def tcp_ping(ip, wait):
    """For systems where ping is missing or not allowed: time a connection instead."""
    for port in (443, 80):
        t0 = time.perf_counter()
        try:
            socket.create_connection((ip, port), wait).close()
        except ConnectionRefusedError:
            pass
        except OSError:
            continue
        return ip, (time.perf_counter() - t0) * 1000, True
    return None, None, False


def resolve(host):
    try:
        found = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except OSError:
        raise Fail("Couldn't find that host.")
    return min(found, key=lambda x: x[0] != socket.AF_INET)[4][0]


def my_addresses():
    """(interface, address) pairs, without loopback."""
    if WIN:
        rows = powershell("ConvertTo-Json -Compress @(Get-NetIPAddress | Where-Object {$_.AddressState -eq 'Preferred' -and "
                          "$_.IPAddress -notmatch '^(127\\.|::1$|fe80|169\\.254)'} | Select-Object InterfaceAlias,IPAddress)")
        return [(r["InterfaceAlias"], r["IPAddress"]) for r in rows]
    rows = [(name, ip) for name, ip, _ in ipv4_interfaces() if not ip.startswith("127.")]
    for line in slurp("/proc/net/if_inet6").splitlines():
        f = line.split()
        if len(f) == 6 and f[3] == "00":        # global scope
            rows.append((f[5], str(ipaddress.IPv6Address(bytes.fromhex(f[0])))))
    return rows


def ipv4_interfaces():
    import fcntl
    rows = []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        for _, name in socket.if_nameindex():
            req = struct.pack("256s", name.encode()[:15])
            try:                                # SIOCGIFADDR, SIOCGIFNETMASK
                ip, mask = (socket.inet_ntoa(fcntl.ioctl(s, op, req)[20:24]) for op in (0x8915, 0x891B))
            except OSError:
                continue
            rows.append((name, ip, bin(int(ipaddress.IPv4Address(mask))).count("1")))
    return rows


def home_network():
    """(interface, my ip, prefix length, router) for the main connection."""
    if WIN:
        r = powershell("$r = Get-NetRoute -DestinationPrefix '0.0.0.0/0' | Sort-Object {$_.RouteMetric + $_.InterfaceMetric} | Select-Object -First 1; "
                       "if ($r) { $a = Get-NetIPAddress -InterfaceIndex $r.InterfaceIndex -AddressFamily IPv4 | Select-Object -First 1; "
                       "ConvertTo-Json -Compress @{dev=$r.InterfaceAlias; gw=$r.NextHop; ip=$a.IPAddress; len=$a.PrefixLength} }")
        return (r[0]["dev"], r[0]["ip"], r[0]["len"], r[0]["gw"]) if r and r[0].get("ip") else None
    best = None
    for line in slurp("/proc/net/route").splitlines()[1:]:
        f = line.split()
        if f[1] == "00000000" and f[7] == "00000000" and (best is None or int(f[6]) < best[2]):
            best = f[0], socket.inet_ntoa(struct.pack("=I", int(f[2], 16))), int(f[6])
    for name, ip, n in ipv4_interfaces() if best else []:
        if name == best[0]:
            return name, ip, n, best[1]
    return None


def neighbours():
    """ip -> MAC address for devices this PC has talked to."""
    if WIN:
        rows = powershell("ConvertTo-Json -Compress @(Get-NetNeighbor -AddressFamily IPv4 | Where-Object {$_.LinkLayerAddress} | Select-Object IPAddress,LinkLayerAddress)")
        pairs = [(r["IPAddress"], r["LinkLayerAddress"].replace("-", ":").lower()) for r in rows]
    else:
        pairs = [(f[0], f[3]) for f in map(str.split, slurp("/proc/net/arp").splitlines()[1:]) if len(f) > 3 and f[2] != "0x0"]
    return {ip: mac for ip, mac in pairs if mac not in ("00:00:00:00:00:00", "ff:ff:ff:ff:ff:ff")}


def processes():
    """pid -> (name, CPU seconds used, memory in bytes)."""
    out = {}
    if WIN:
        snap, e = k32.CreateToolhelp32Snapshot(2, 0), ProcEntry()
        e.size = ctypes.sizeof(e)
        more = k32.Process32FirstW(snap, ctypes.byref(e))
        while more:
            cpu = mem = 0
            h = k32.OpenProcess(0x1000, False, e.pid)       # QUERY_LIMITED_INFORMATION
            if h:
                a, b, kt, ut = (ctypes.c_uint64() for _ in range(4))
                if k32.GetProcessTimes(h, *map(ctypes.byref, (a, b, kt, ut))):
                    cpu = (kt.value + ut.value) / 1e7
                m = ProcMem()
                m.cb = ctypes.sizeof(m)
                if k32.K32GetProcessMemoryInfo(h, ctypes.byref(m), m.cb):
                    mem = m.private
                k32.CloseHandle(h)
            if e.pid:
                out[e.pid] = (e.exe[:-4] if e.exe.lower().endswith(".exe") else e.exe, cpu, mem)
            more = k32.Process32NextW(snap, ctypes.byref(e))
        k32.CloseHandle(snap)
        return out
    tick, page = os.sysconf("SC_CLK_TCK"), os.sysconf("SC_PAGE_SIZE")
    for pid in filter(str.isdigit, os.listdir("/proc")):
        s = slurp(f"/proc/{pid}/stat")
        if ")" in s:
            f = s[s.rindex(")") + 2:].split()
            out[int(pid)] = (s[s.index("(") + 1:s.rindex(")")], (int(f[11]) + int(f[12])) / tick, int(f[21]) * page)
    return out


def listeners():
    """[(port, address, program, [pids])] for everything accepting connections."""
    rows = {}
    if WIN:
        names = processes()
        for r in powershell("ConvertTo-Json -Compress @(Get-NetTCPConnection -State Listen | Select-Object LocalAddress,LocalPort,OwningProcess)"):
            pid = r["OwningProcess"]
            name = names.get(pid, ("?",))[0]
            rows.setdefault((r["LocalPort"], name), (r["LocalAddress"], set()))[1].add(pid)
    else:
        socks = {}
        for path, size in (("/proc/net/tcp", 4), ("/proc/net/tcp6", 16)):
            for line in slurp(path).splitlines()[1:]:
                f = line.split()
                if f[3] == "0A":                # LISTEN
                    raw, port = f[1].split(":")
                    b = b"".join(struct.pack("=I", int(raw[i:i + 8], 16)) for i in range(0, size * 2, 8))
                    socks[f[9]] = (int(port, 16), str(ipaddress.ip_address(b)))
        owner = {}
        for pid in filter(str.isdigit, os.listdir("/proc")):
            try:
                for fd in os.listdir(f"/proc/{pid}/fd"):
                    m = re.fullmatch(r"socket:\[(\d+)\]", os.readlink(f"/proc/{pid}/fd/{fd}"))
                    if m and m[1] in socks:
                        owner.setdefault(m[1], set()).add(int(pid))
            except OSError:                     # gone, or another user's
                continue
        for inode, (port, addr) in socks.items():
            pids = owner.get(inode, set())
            name = slurp(f"/proc/{min(pids)}/comm").strip() if pids else "?"
            rows.setdefault((port, name), (addr, set()))[1].update(pids)
    return [(port, addr, name, sorted(p)) for (port, name), (addr, p) in sorted(rows.items())]


def cpu_times():
    """[(total, idle)] with the whole CPU first, then each core."""
    if WIN:
        buf, got = (CpuPerf * 256)(), wt.ULONG()
        ntdll.NtQuerySystemInformation(8, buf, ctypes.sizeof(buf), ctypes.byref(got))
        rows = [(c.kernel + c.user, c.idle) for c in buf[:got.value // ctypes.sizeof(CpuPerf)]]
        return [(sum(r[0] for r in rows), sum(r[1] for r in rows))] + rows
    rows = [list(map(int, x.split()[1:9])) for x in slurp("/proc/stat").splitlines() if x.startswith("cpu")]
    return [(sum(r), r[3] + r[4]) for r in rows]


def memory():
    """(total, available, swap total, swap free) in bytes."""
    if WIN:
        m = MemStatus()
        m.cb = ctypes.sizeof(m)
        k32.GlobalMemoryStatusEx(ctypes.byref(m))
        return m.total, m.avail, 0, 0
    m = {k: int(v.split()[0]) * 1024 for k, v in (x.split(":") for x in slurp("/proc/meminfo").splitlines())}
    return m["MemTotal"], m["MemAvailable"], m.get("SwapTotal", 0), m.get("SwapFree", 0)


def uptime():
    return k32.GetTickCount64() // 1000 if WIN else int(float(slurp("/proc/uptime").split()[0]))


def net_bytes():
    """Total bytes (received, sent) over real network cards."""
    if WIN:
        r = run(["netstat", "-e"])
        for line in r.stdout.splitlines() if r else []:
            n = re.findall(r"\d+", line)        # the words are translated, the numbers aren't
            if len(n) == 2:
                return int(n[0]), int(n[1])
        return 0, 0
    rows = [x.split(":") for x in slurp("/proc/net/dev").splitlines() if ":" in x]
    real = [r[1].split() for r in rows if os.path.exists(f"/sys/class/net/{r[0].strip()}/device")]
    v = real or [r[1].split() for r in rows if r[0].strip() != "lo"]        # containers have only virtual ones
    return sum(int(x[0]) for x in v), sum(int(x[8]) for x in v)


def cpu_temp():
    best = 0
    for d in os.listdir("/sys/class/hwmon") if os.path.isdir("/sys/class/hwmon") else []:
        if slurp(f"/sys/class/hwmon/{d}/name").strip() in ("coretemp", "k10temp", "zenpower", "cpu_thermal"):
            t = slurp(f"/sys/class/hwmon/{d}/temp1_input").strip()
            best = max(best, int(t) / 1000 if t.isdigit() else 0)
    return best


def disk_use(path):
    """Bytes a file or folder takes up. Stays on one drive and doesn't follow links."""
    if not WIN:
        r = run(["du", "-sx", "-k", "--", path])
        if r and r.stdout.split():
            return int(r.stdout.split()[0]) * 1024
    try:
        total, todo = (0, [path]) if os.path.isdir(path) else (os.lstat(path).st_size, [])
    except OSError:
        return 0
    while todo:
        try:
            with os.scandir(todo.pop()) as it:
                for e in it:
                    try:
                        st = e.stat(follow_symlinks=False)
                        attrs = getattr(st, "st_file_attributes", 0)
                        if attrs & 0x400:                   # a link or junction to somewhere else
                            continue
                        if e.is_dir(follow_symlinks=False):
                            todo.append(e.path)
                        elif not attrs & 0x401000:          # skip OneDrive files that are only in the cloud
                            total += st.st_size
                    except OSError:
                        continue
        except OSError:
            continue
    return total


def notify(title, text, bad):
    if WIN:
        powershell("[void][Windows.UI.Notifications.ToastNotificationManager,Windows.UI.Notifications,ContentType=WindowsRuntime]; "
                   "$x=[Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent(1); $t=$x.GetElementsByTagName('text'); "
                   "[void]$t[0].AppendChild($x.CreateTextNode($env:KIT_A)); [void]$t[1].AppendChild($x.CreateTextNode($env:KIT_B)); "
                   "$id='{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe'; "
                   "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($id).Show([Windows.UI.Notifications.ToastNotification]::new($x))",
                   KIT_A=title, KIT_B=text)
    else:
        run(["notify-send", "-a", "kit", "-u", "critical" if bad else "normal", title, text])


def kill_tree(p):
    """Stop a program we started, along with anything it started."""
    if WIN:
        run(["taskkill", "/T", "/F", "/PID", str(p.pid)])
    else:
        try:
            os.killpg(p.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass


class Runner:
    """A child process whose output is collected by a thread, so the screen never waits on it."""

    def __init__(self, cmd, **kw):
        extra = {"creationflags": NO_WINDOW} if WIN else {"start_new_session": True}
        self.p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, bufsize=0, **extra, **kw)
        self.q, self.dead, self.ended = queue.Queue(64), False, None
        self.t = threading.Thread(target=self.reader, daemon=True)
        self.t.start()

    def reader(self):
        while not self.dead:
            b = self.p.stdout.read(65536)
            if not b:
                return
            while not self.dead:                # a full queue makes a noisy program wait
                try:
                    self.q.put(b, timeout=.2)
                    break
                except queue.Full:
                    pass

    def finished(self):
        if self.p.poll() is None:
            return False
        self.ended = self.ended or time.time()
        return not self.t.is_alive() or time.time() - self.ended > 1

    def read(self, limit):
        out = b""
        for _ in range(limit):
            try:
                out += self.q.get_nowait()
            except queue.Empty:
                break
        return out

    def stop(self):
        self.dead = True
        kill_tree(self.p)
        try:
            self.p.wait(3)
        except subprocess.TimeoutExpired:
            self.p.kill()
            self.p.wait()


class UnixTerm:
    def __init__(self):
        import termios, tty
        self.saved = termios.tcgetattr(0)
        tty.setraw(0)

    def close(self):
        import termios
        termios.tcsetattr(0, termios.TCSADRAIN, self.saved)

    @staticmethod
    def write(s):
        b = s.encode("utf-8", "replace")
        while b:
            b = b[os.write(1, b):]

    def read(self, wait):
        """Keys typed within `wait` seconds; '' for none, None when the terminal is gone."""
        if not select.select([0], [], [], wait)[0]:
            return ""
        data = os.read(0, 65536)
        if not data:
            return None
        while data.count(b"\x1b[200~") > data.count(b"\x1b[201~") or self.partial(data):
            if not select.select([0], [], [], .5)[0]:
                break
            data += os.read(0, 65536)
        return data.decode("utf-8", "replace")

    @staticmethod
    def partial(b):
        try:
            b.decode()
            return False
        except UnicodeDecodeError as e:
            return e.end == len(b) and "unexpected end" in e.reason


class WinTerm:
    """Raw console input. Asking for VT input makes Windows send the same key codes as Linux."""

    def __init__(self):
        self.i = console_mode(-10, on=0x200, off=0x7 | 0x40)    # no line editing, echo, Ctrl+C trap or mouse select
        self.o = console_mode(-11, on=0x5)
        if not self.i or not self.o:
            self.close()
            raise Fail("This console is too old. Try Windows Terminal, free in the Microsoft Store.")

        class Key(ctypes.Structure):
            _fields_ = [("type", wt.WORD), ("pad", wt.WORD), ("down", wt.BOOL), ("repeat", wt.WORD), ("vk", wt.WORD),
                        ("scan", wt.WORD), ("ch", wt.WORD), ("ctrl", wt.DWORD)]
        self.recs = (Key * 512)()
        k32.WaitForSingleObject.argtypes = [wt.HANDLE, wt.DWORD]
        k32.ReadConsoleInputW.argtypes = [wt.HANDLE, ctypes.c_void_p, wt.DWORD, ctypes.POINTER(wt.DWORD)]

    def close(self):
        for saved in (self.i, self.o):
            if saved:
                k32.SetConsoleMode(*saved)

    @staticmethod
    def write(s):
        sys.stdout.write(s)
        sys.stdout.flush()

    def grab(self, wait):
        if k32.WaitForSingleObject(self.i[0], int(wait * 1000)) != 0:
            return b""
        n, out = wt.DWORD(), b""
        if not k32.ReadConsoleInputW(self.i[0], self.recs, 512, ctypes.byref(n)):
            return None
        for r in self.recs[:n.value]:
            if r.type == 1 and r.ch and (r.down or r.vk == 0x12):       # Alt+numpad arrives when Alt is let go
                out += struct.pack("<H", r.ch) * max(1, r.repeat)
        return out

    def read(self, wait):
        data = self.grab(wait)
        if not data:
            return None if data is None else ""
        a, b = ("\x1b[200~".encode("utf-16-le"), "\x1b[201~".encode("utf-16-le"))
        while more := self.grab(.5 if data.count(a) > data.count(b) else .004 if data[-2:] == b"\x1b\0" or len(data) > 40 else 0):
            data += more
        return data.decode("utf-16-le", "replace")


# ───────────────────────────── network tools ─────────────────────────────
@tool("ping", "Network", "live latency graph", ("host", None), ("how many", "12"), alias=("latency",))
def t_ping(host, count):
    host, n = host_of(host), number(count, "Count", 1, 10000)
    ip = resolve(host)
    head(f"ping {host}" + (f" ({ip})" if ip != host else ""))
    ms, room = [], max(10, columns() - 24)
    for i in range(1, n + 1):
        t0 = time.time()
        _, v, ok = ping_once(ip)
        if ok and v is not None:
            ms.append(v)
            c = GREEN if v < 50 else YELLOW if v < 120 else RED
            say(f"  {fg(DIM, str(i).rjust(3))} {fg(c, f'{v:8.1f} ms')}  {bar(v / max(60, max(ms)), room, c)}")
        else:
            say(f"  {fg(DIM, str(i).rjust(3))} {fg(RED, '    lost   ')}  {fg(RED, '×')}")
        if i < n:
            time.sleep(max(0, .5 - (time.time() - t0)))
    if not ms:
        raise Fail("No replies. It may be down or blocking ping.")
    jit = sum(abs(a - b) for a, b in zip(ms, ms[1:])) / max(1, len(ms) - 1)
    say()
    kv("best / avg", f"{min(ms):.1f} / {sum(ms) / len(ms):.1f} ms", GREEN)
    kv("worst", f"{max(ms):.1f} ms")
    kv("jitter", f"{jit:.1f} ms")
    kv("lost", f"{n - len(ms)} of {n}", RED if len(ms) < n else GREEN)


@tool("dns", "Network", "A, AAAA, MX, TXT, NS records", ("domain", None), alias=("dig", "records"))
def t_dns(domain):
    d, found = host_of(domain), False
    head(f"DNS for {d}")
    kinds = ["A", "AAAA", "CNAME", "MX", "NS", "TXT", "CAA", "SOA"]
    with cf.ThreadPoolExecutor(8) as ex:
        for k, rows in zip(kinds, ex.map(lambda k: dig(d, k), kinds)):
            for i, r in enumerate(rows):
                found = True
                kv(k if i == 0 else "", r, w=8)
    if not found:
        raise Fail("No records found.")


@tool("ip", "Network", "your local and public IP", alias=("myip",))
def t_ip():
    head("Your addresses")
    for name, addr in my_addresses():
        kv(name, addr)
    try:
        _, _, r = fetch("https://one.one.one.one/cdn-cgi/trace")
        info = dict(x.split("=", 1) for x in r.read(4000).decode().splitlines() if "=" in x)
        kv("public", info["ip"], GREEN)
        kv("country", info.get("loc", "?"))
    except (OSError, KeyError):
        kv("public", "couldn't reach the internet", RED)


@tool("speed", "Network", "internet speed test (uses real data)", alias=("speedtest",))
def t_speed():
    host, results = "speed.cloudflare.com", {}
    head("Speed test via Cloudflare")

    def down(end, box):
        while time.time() < end:
            c = http.client.HTTPSConnection(host, timeout=10)
            c.request("GET", "/__down?bytes=25000000", headers=UA)
            r = c.getresponse()
            if r.status != 200:
                raise Fail(f"The speed server said no ({r.status}). Try again in a bit.")
            while time.time() < end:
                b = r.read(65536)
                if not b:
                    break
                box[0] += len(b)
            c.close()

    def up(end, box):
        blob = os.urandom(65536)
        while time.time() < end:
            c = http.client.HTTPSConnection(host, timeout=10)
            n = 64
            c.putrequest("POST", "/__up")
            for k, v in {**UA, "Content-Length": str(n * len(blob))}.items():
                c.putheader(k, v)
            c.endheaders()
            for _ in range(n):
                if time.time() > end:
                    break
                c.send(blob)
                box[0] += len(blob)
            else:
                c.getresponse().read()
            c.close()

    for label, fn, col in (("download", down, CYAN), ("upload", up, PURPLE)):
        boxes, t0 = [[0] for _ in range(4)], time.time()
        end, last, best = t0 + 6, 0, 1
        with cf.ThreadPoolExecutor(4) as ex:
            jobs = [ex.submit(fn, end, b) for b in boxes]
            tick = t0
            while time.time() < end and not all(j.done() for j in jobs):
                time.sleep(0.5)
                now, tot = time.time(), sum(b[0] for b in boxes)
                rate = (tot - last) * 8 / 1e6 / (now - tick)
                last, tick, best = tot, now, max(best, rate)
                say(f"  {fg(DIM, label.ljust(9))}{fg(col, f'{rate:7.1f} Mbps')}  "
                    + bar(rate / best, max(8, columns() - 28), col))
            for j in jobs:
                j.result()
        results[label] = sum(b[0] for b in boxes) * 8 / 1e6 / (time.time() - t0)
    say()
    for k, v in results.items():
        kv(k, f"{v:.1f} Mbps", GREEN)


PORTS = {21: "FTP", 22: "SSH", 25: "SMTP", 53: "DNS", 80: "HTTP", 110: "POP3", 143: "IMAP", 443: "HTTPS",
         445: "SMB", 587: "SMTP", 993: "IMAPS", 1433: "MSSQL", 3000: "dev server", 3306: "MySQL",
         3389: "RDP", 5173: "Vite", 5432: "Postgres", 5900: "VNC", 6379: "Redis", 8000: "HTTP alt",
         8080: "HTTP alt", 8443: "HTTPS alt", 9000: "HTTP alt", 25565: "Minecraft", 27017: "MongoDB"}


@tool("ports", "Network", "which common ports are open", ("host", None))
def t_ports(host):
    host = host_of(host)
    try:
        addr = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)[0][4][0]
    except OSError:
        raise Fail("Couldn't find that host.")
    head(f"{host} ({addr})")

    def probe(p):
        try:
            with socket.create_connection((host, p), 2):
                return True
        except OSError:
            return False
    with cf.ThreadPoolExecutor(25) as ex:
        hits = [p for p, ok in zip(PORTS, ex.map(probe, PORTS)) if ok]
    for p in hits:
        say(f"  {fg(GREEN, '●')} {fg(CREAM, str(p).ljust(7), True)}{fg(DIM, PORTS[p])}")
    say(fg(DIM, f"  {len(hits)} open, {len(PORTS) - len(hits)} closed or filtered"))


# ───────────────────────────── website tools ─────────────────────────────
def cert_info(host, port=443):
    with socket.create_connection((host, port), 8) as raw:
        with ssl.create_default_context().wrap_socket(raw, server_hostname=host) as s:
            return s.getpeercert(), s.version(), s.cipher()[0]


def cert_left(cert):
    return ssl.cert_time_to_seconds(cert["notAfter"]) - time.time()


def left_color(secs):
    return RED if secs < 14 * 86400 else YELLOW if secs < 30 * 86400 else GREEN


@tool("domain", "Websites", "owner, registrar, expiry, DNS, SSL", ("domain", None), alias=("whois",))
def t_domain(domain):
    d = name = host_of(domain)
    data = None
    while name.count(".") >= 1:
        status, _, r = fetch("https://rdap.org/domain/" + name)
        if status == 200:
            data = json.load(r)
            break
        if status != 404:
            raise Fail(f"The registry lookup failed (HTTP {status}). Try again shortly.")
        name = name.split(".", 1)[1]
    head(d if not data else name)
    if data:
        for e in data.get("entities", []):
            card = {x[0]: x[3] for x in (e.get("vcardArray") or [0, []])[1] if len(x) > 3}
            for role in e.get("roles", []):
                who = card.get("fn") or card.get("org")
                if role in ("registrar", "registrant") and who:
                    kv("owner" if role == "registrant" else role, who)
        for ev in data.get("events", []):
            label = {"registration": "registered", "expiration": "expires",
                     "last changed": "updated"}.get(ev.get("eventAction"))
            if label:
                t = dt.datetime.fromisoformat(re.sub(r"\.\d+", "", ev["eventDate"]).replace("Z", "+00:00"))
                t = t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)
                secs = t.timestamp() - time.time()
                kv(label, f"{stamp(t, '%b %-d %Y')}  ({ago(secs)})", left_color(secs) if label == "expires" else CREAM)
        kv("nameservers", ", ".join(n.get("ldhName", "").lower() for n in data.get("nameservers", [])) or "none")
        kv("status", ", ".join(data.get("status", [])) or "none", DIM)
    else:
        kv("registry", "no public record: unregistered, or this ending isn't supported", YELLOW)
    a = [x for x in dig(d, "A") if not x.endswith(".")]      # skip CNAME hops
    kv("points to", ", ".join(a) or "nothing", CREAM if a else YELLOW)
    if a:
        try:
            left = cert_left(cert_info(d)[0])
            kv("SSL", f"valid, expires {ago(left)}", left_color(left))
        except ssl.SSLError as e:
            kv("SSL", getattr(e, "verify_message", "") or "handshake failed", RED)
        except OSError:
            kv("SSL", "nothing on port 443", YELLOW)


@tool("ssl", "Websites", "certificate and expiry", ("site", None), alias=("cert", "tls"))
def t_ssl(site):
    h = host_of(site)
    head(f"Certificate for {h}")
    try:
        c, ver, cipher = cert_info(h)
    except ssl.SSLCertVerificationError as e:
        raise Fail(f"Certificate is NOT valid: {e.verify_message}")
    flat = lambda x: {k: v for grp in x for k, v in grp}
    left = cert_left(c)
    kv("valid", "yes", GREEN)
    kv("issued to", flat(c["subject"]).get("commonName", "(see names)"))
    kv("issued by", flat(c["issuer"]).get("organizationName", "?"))
    kv("expires", f"{when(dt.datetime.fromtimestamp(time.time() + left))}  ({ago(left)})", left_color(left))
    kv("protocol", f"{ver}, {cipher}")
    names = [v for _, v in c.get("subjectAltName", ())]
    kv("names", ", ".join(names[:12]) + (f" +{len(names) - 12} more" if len(names) > 12 else ""), DIM)


def code_color(s):
    return GREEN if s < 300 else BLUE if s < 400 else YELLOW if s < 500 else RED


@tool("headers", "Websites", "HTTP headers + security check", ("url", None))
def t_headers(url):
    status, h, _ = fetch(url_of(url), follow=False)
    head(f"HTTP {status}")
    for k, v in h.items():
        say("  " + fg(BLUE, clean(k)) + fg(DIM, ": ") + fg(CREAM, clean(v)[:300] + ("…" if len(v) > 300 else "")))
    say()
    head("Security headers")
    for k in ("Strict-Transport-Security", "Content-Security-Policy", "X-Content-Type-Options",
              "X-Frame-Options", "Referrer-Policy"):
        say("  " + (fg(GREEN, "✓ ") if h.get(k) else fg(RED, "✗ ")) + fg(CREAM if h.get(k) else DIM, k))


@tool("redirects", "Websites", "follow the redirect chain", ("url", None))
def t_redirects(url):
    url = url_of(url)
    head("Redirect chain")
    for i in range(12):
        status, h, _ = fetch(url, follow=False)
        say(f"  {fg(DIM, str(i + 1).rjust(2))} {fg(code_color(status), str(status), True)}  {fg(CREAM, clean(url))}")
        if status not in (301, 302, 303, 307, 308) or not h.get("Location"):
            return
        url = url_of(urllib.parse.urljoin(url, h["Location"]))
    raise Fail("Too many redirects. That's probably a loop.")


@tool("timing", "Websites", "what makes a site slow", ("url", None), alias=("slow", "perf"))
def t_timing(url):
    u = urllib.parse.urlsplit(url_of(url))
    tls_on, marks = u.scheme == "https", [time.perf_counter()]
    mark = lambda: marks.append(time.perf_counter())
    port = u.port or (443 if tls_on else 80)
    found = socket.getaddrinfo(u.hostname, port, type=socket.SOCK_STREAM)
    mark()
    s = None
    for fam, kind, proto, _, addr in found:
        try:
            s = socket.socket(fam, kind, proto)
            s.settimeout(10)
            s.connect(addr)
            break
        except OSError:
            s.close()
            s = None
    if not s:
        raise Fail("Couldn't connect to that site.")
    mark()
    if tls_on:
        s = ssl.create_default_context().wrap_socket(s, server_hostname=u.hostname)
    mark()
    c = http.client.HTTPConnection(u.hostname, port, timeout=30)
    c.sock, got = s, 0
    c.putrequest("GET", (u.path or "/") + ("?" + u.query if u.query else ""), skip_host=True)
    for k, v in {"Host": u.netloc.rpartition("@")[2], "Connection": "close", **UA}.items():
        c.putheader(k, v)
    c.endheaders()
    r = c.getresponse()
    mark()
    while b := r.read(65536):
        got += len(b)
    mark()
    total = marks[-1] - marks[0]
    head(f"{u.hostname}  HTTP {r.status}")
    steps = [(n, a - marks[0], b - marks[0], c) for n, a, b, c in zip(
        ("DNS lookup", "connect", "TLS", "server think", "download"), marks, marks[1:], (CYAN, BLUE, PURPLE, ORANGE, GREEN))]
    room = max(10, columns() - 32)
    for name, a, b, c in steps:
        x, n = min(room - 1, int(a / total * room)), max(1, round((b - a) / total * room))
        say(f"  {fg(DIM, name.ljust(13))}{fg(c, f'{(b - a) * 1000:7.0f} ms')}  {' ' * x}{fg(c, '█' * min(n, room - x))}")
    say()
    kv("total", f"{total * 1000:.0f} ms for {size(got)}", GREEN if total < 0.6 else YELLOW if total < 2 else RED)
    kv("slowest part", max(steps, key=lambda s: s[2] - s[1])[0])
    if 300 <= r.status < 400:
        kv("note", "this address redirects; try the final one (kit redirects)", YELLOW)


@tool("watch", "Websites", "alert me when a site goes down", ("url", None), ("check every (seconds)", "30"))
def t_watch(url, every):
    url, every, was = url_of(url), number(every, "Seconds", 5, 86400), None
    name = urllib.parse.urlsplit(url).hostname
    head(f"Watching {name} every {every}s")
    while True:
        t0 = time.time()
        try:
            status, _, _ = fetch(url)
            up, note = status < 500, f"HTTP {status}"
        except OSError as e:
            up, note = False, str(getattr(e, "reason", e))
        ms = (time.time() - t0) * 1000
        say(f"  {fg(DIM, clock().rjust(11))}  "
            + (fg(GREEN, "● up  ") if up else fg(RED, "● DOWN")) + f"  {fg(CREAM, clean(note))}  {fg(DIM, f'{ms:.0f} ms')}")
        if (was is None and not up) or (was is not None and was != up):
            msg = f"{name} is {'back up' if up else 'DOWN'}"
            notify(msg, clean(note), not up)
            say(fg(GREEN if up else RED, f"  → {msg}", True))
        was = up
        time.sleep(every)


# ───────────────────────────── dev tools ─────────────────────────────
def paint_json(o, ind=0):
    pad = "  " * (ind + 1)
    if isinstance(o, (dict, list)) and o:
        isd = isinstance(o, dict)
        rows = [pad + (fg(BLUE, json.dumps(k, ensure_ascii=False)) + ": " + paint_json(v, ind + 1) if isd
                       else paint_json(k, ind + 1)) for k, v in (o.items() if isd else ((x, 0) for x in o))]
        return ("{" if isd else "[") + "\n" + ",\n".join(rows) + "\n" + "  " * ind + ("}" if isd else "]")
    s = json.dumps(o, ensure_ascii=False)
    s = "".join(ch if ch.isprintable() else "\\u%04x" % ord(ch) if ord(ch) < 65536 else "?" for ch in s)
    return fg(GREEN if isinstance(o, str) else PURPLE if isinstance(o, bool) or o is None else YELLOW, s)


def text_or_file(s):
    if s.startswith("@"):
        with open(os.path.expanduser(s[1:].strip()), encoding="utf-8") as f:
            return f.read()
    return s


@tool("json", "Dev", "format and check JSON", ("JSON, or @file", None), alias=("format",))
def t_json(s):
    s = text_or_file(s)
    try:
        say(paint_json(json.loads(s)))
    except json.JSONDecodeError as e:
        line = s.splitlines()[e.lineno - 1] if s.splitlines() else ""
        a = max(0, e.colno - 30)
        say("  " + fg(CREAM, clean(line[a:a + 60])))
        say("  " + " " * (e.colno - 1 - a) + fg(RED, "^", True))
        raise Fail(f"{e.msg} at line {e.lineno}, column {e.colno}")
    except RecursionError:
        raise Fail("That JSON is nested too deeply to show.")


def b64d(s):
    s = re.sub(r"\s", "", s).replace("-", "+").replace("_", "/")
    return base64.b64decode(s.rstrip("=") + "=" * (-len(s.rstrip("=")) % 4), validate=True)


@tool("jwt", "Dev", "decode a token (stays on this PC)", ("token", None), alias=("token",))
def t_jwt(tok):
    p = tok.strip().removeprefix("Bearer ").split(".")
    if len(p) != 3:
        raise Fail("A JWT has three parts separated by dots.")
    try:
        h, b = json.loads(b64d(p[0])), json.loads(b64d(p[1]))
    except ValueError:
        raise Fail("Couldn't decode that. It isn't a readable JWT.")
    head("Header")
    say(paint_json(h))
    head("Payload")
    say(paint_json(b))
    say()
    for k, lab in (("iat", "issued"), ("nbf", "valid from"), ("exp", "expires")):
        v = b.get(k) if isinstance(b, dict) else None
        if isinstance(v, (int, float)):
            kv(lab, f"{when(dt.datetime.fromtimestamp(v))}  ({ago(v - time.time())})",
               RED if k == "exp" and v < time.time() else CREAM)
    say(fg(DIM, "  Decoded only. The signature was not verified."))


@tool("b64", "Dev", "Base64 encode and decode", ("text", None), alias=("base64",))
def t_b64(s):
    head("Encoded")
    say("  " + fg(CREAM, base64.b64encode(s.encode()).decode()))
    try:
        d = b64d(s).decode()
        if d:
            head("Decoded")
            for line in d.splitlines():
                say("  " + fg(GREEN, clean(line)))
    except (binascii.Error, ValueError):
        say(fg(DIM, "  (the input isn't Base64 text, so nothing to decode)"))


@tool("url", "Dev", "URL encode, decode, and split", ("text or URL", None), alias=("urlencode",))
def t_url(s):
    kv("encoded", urllib.parse.quote(s, safe=""))
    kv("decoded", urllib.parse.unquote(s), GREEN)
    p = urllib.parse.urlsplit(s)
    if p.scheme and p.netloc:
        say()
        for k in ("scheme", "netloc", "path", "fragment"):
            if getattr(p, k):
                kv(k, getattr(p, k))
        for k, v in urllib.parse.parse_qsl(p.query, keep_blank_values=True):
            kv("?" + clean(k), v, PURPLE)


@tool("hash", "Dev", "MD5, SHA-1, SHA-256, SHA-512", ("text, or @file", None), alias=("sha256", "md5", "checksum"))
def t_hash(s):
    hs = [hashlib.new(n) for n in ("md5", "sha1", "sha256", "sha512")]
    if s.startswith("@"):
        with open(os.path.expanduser(s[1:].strip()), "rb") as f:
            while b := f.read(1 << 20):
                for h in hs:
                    h.update(b)
    else:
        for h in hs:
            h.update(s.encode())
    for h in hs:
        kv(h.name, h.hexdigest(), w=8)


@tool("uuid", "Dev", "fresh UUIDs", ("how many", "5"), alias=("guid",))
def t_uuid(n):
    for _ in range(number(n, "Count", 1, 1000)):
        say("  " + fg(CREAM, uuid.uuid4()))


@tool("password", "Dev", "strong random passwords", ("length", "20"), alias=("pw", "secret"))
def t_password(n):
    n, sym = number(n, "Length", 8, 256), "!@#$%^&*-_=+?"
    pools = (string.ascii_lowercase, string.ascii_uppercase, string.digits, sym)
    for _ in range(5):
        while True:
            p = "".join(secrets.choice("".join(pools)) for _ in range(n))
            if all(set(p) & set(x) for x in pools):
                break
        say("  " + fg(CREAM, p, True))
    say(fg(DIM, f"  about {n * math.log2(sum(map(len, pools))):.0f} bits of randomness each"))


@tool("time", "Dev", "convert timestamps", ("timestamp, date, or now", "now"), alias=("epoch", "unix"))
def t_time(s):
    s, d = s.strip(), None
    try:
        if s.lower() == "now":
            d = dt.datetime.now().astimezone()
        elif re.fullmatch(r"-?\d+(\.\d+)?", s):
            v = float(s)
            d = dt.datetime.fromtimestamp(v / 1000 if abs(v) > 1e11 else v).astimezone()
        else:
            try:
                d = dt.datetime.fromisoformat(re.sub("[zZ]$", "+00:00", s)).astimezone()
            except ValueError:
                d = dt.datetime.strptime(s.upper(), "%Y-%m-%d %I:%M %p").astimezone()
    except (ValueError, OverflowError, OSError):
        raise Fail("Try 1766361600, 2026-12-25, or 2026-12-25 5:30 PM")
    kv("local", when(d), GREEN)
    kv("UTC", stamp(d.astimezone(dt.timezone.utc), "%a %b %-d %Y, %-I:%M:%S %p"))
    kv("unix", int(d.timestamp()))
    kv("milliseconds", int(d.timestamp() * 1000))
    kv("ISO", d.isoformat(timespec="seconds"))
    kv("relative", ago(d.timestamp() - time.time()))


@tool("regex", "Dev", "test a pattern on some text", ("pattern", None), ("text", None))
def t_regex(pat, text):
    try:
        ms = [m for m in re.finditer(pat, text)]
    except re.error as e:
        raise Fail(f"Bad pattern: {e}")
    out, at = "", 0
    for i, m in enumerate(ms):
        out += clean(text[at:m.start()]) + bg((120, 62, 44) if i % 2 else (60, 80, 130), clean(m[0]))
        at = m.end()
    say("  " + out + clean(text[at:]))
    say()
    kv("matches", len(ms), GREEN if ms else RED)
    for i, m in enumerate(ms[:50], 1):
        named = {v: k for k, v in m.re.groupindex.items()}
        gs = "  ".join(f"{named.get(j, j)}={g!r}" for j, g in enumerate(m.groups(), 1))
        kv(f"#{i} at {m.start()}", f"{m[0]!r}  {gs}")


@tool("color", "Dev", "convert hex and RGB, with shades", ("color, like #d97757", None), alias=("hex", "rgb"))
def t_color(s):
    h = s.strip().lstrip("#")
    if re.fullmatch(r"[0-9a-fA-F]{3}", h):
        h = "".join(c * 2 for c in h)
    if re.fullmatch(r"[0-9a-fA-F]{6}", h):
        c = tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
    else:
        c = tuple(map(int, re.findall(r"\d+", s)))
        if len(c) != 3 or max(c) > 255:
            raise Fail("Try #d97757, d97, or rgb(217, 119, 87)")
    for _ in range(3):
        say("  " + bg(c, " " * 24))
    H, L, S = colorsys.rgb_to_hls(*(x / 255 for x in c))
    kv("hex", "#%02x%02x%02x" % c, c)
    kv("rgb", "rgb(%d, %d, %d)" % c)
    kv("hsl", f"hsl({H * 360:.0f}, {S * 100:.0f}%, {L * 100:.0f}%)")
    lum = sum(w * (x / 12.92 if x <= .04045 else ((x + .055) / 1.055) ** 2.4)
              for w, x in zip((.2126, .7152, .0722), (v / 255 for v in c)))
    kv("vs white", f"{1.05 / (lum + .05):.1f}:1 contrast")
    kv("vs black", f"{(lum + .05) / .05:.1f}:1 contrast")
    shades = [mix(c, (0, 0, 0), t) for t in (.6, .4, .2)] + [c] + [mix(c, (255,) * 3, t) for t in (.25, .5, .75)]
    say("  " + "".join(bg(x, " " * 8) for x in shades))
    say("  " + "".join(fg(DIM, ("#%02x%02x%02x" % x).ljust(8)) for x in shades))


# ───────────────────────────── PC tools ─────────────────────────────
def show_ports(rows):
    for port, addr, name, pids in rows:
        pub = addr in ("0.0.0.0", "::")
        say(f"  {fg(CREAM, str(port).ljust(7), True)}{fg(CYAN, clean(name).ljust(18))}"
            f"{fg(DIM, ('pid ' + ','.join(map(str, pids)) if pids else 'system or other user').ljust(24))}"
            + fg(YELLOW if pub else DIM, "all networks" if pub else addr))


@tool("port", "Your PC", "what's using my ports", ("port, or all", "all"), alias=("listening",))
def t_port(p):
    rows = listeners()
    if p != "all":
        n = number(p, "Port", 1, 65535)
        rows = [r for r in rows if r[0] == n]
    head("Listening ports")
    show_ports(rows)
    if not rows:
        say(fg(GREEN, "  Nothing. It's free."))


@tool("killport", "Your PC", "free up a port (asks first)", ("port", None), interactive=True)
def t_killport(p):
    n = number(p, "Port", 1, 65535)
    rows = [r for r in listeners() if r[0] == n]
    if not rows:
        say(fg(GREEN, f"Nothing is using port {n}."))
        return
    show_ports(rows)
    pids = sorted({x for r in rows for x in r[3]} - {0, 4})       # 0 and 4 are Windows itself
    if not pids:
        raise Fail("That belongs to the system or another user, so you'd need admin rights.")
    if input(fg(YELLOW, "Stop it? [y/N] ")).strip().lower() != "y":
        say("Left it alone.")
        return
    # Re-check: the pid could have been reused while the question was open.
    now = {x for r in listeners() if r[0] == n for x in r[3]}
    for pid in now & set(pids):
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    for _ in range(20):
        time.sleep(0.15)
        if not any(r[0] == n for r in listeners()):
            say(fg(GREEN, f"Port {n} is free."))
            return
    raise Fail(f"Asked it to stop, but it's still on port {n}.")


@tool("sys", "Your PC", "CPU, RAM, disk, top apps", alias=("ram", "cpu", "disk"))
def t_sys():
    a = cpu_times()
    time.sleep(0.6)
    use = [1 - (i2 - i1) / max(1, t2 - t1) for (t1, i1), (t2, i2) in zip(a, cpu_times())]
    total, avail, stotal, sfree = memory()
    room = max(10, min(50, columns() - 44))
    hot = lambda x: GREEN if x < .6 else YELLOW if x < .85 else RED

    def row(name, frac, note):
        say(f"  {fg(DIM, name.ljust(8))}{bar(frac, room, hot(frac))} {fg(hot(frac), f'{frac * 100:3.0f}%')}  {fg(DIM, note)}")
    head(socket.gethostname())
    kv("system", system_name(), w=8)
    row("CPU", use[0], f"{len(use) - 1} threads")
    say("  " + fg(DIM, "cores   ") + "".join(fg(hot(u), "▁▂▃▄▅▆▇█"[max(0, min(7, int(u * 8)))]) for u in use[1:]))
    row("RAM", 1 - avail / total, f"{size(total - avail)} of {size(total)}")
    if stotal:
        row("swap", 1 - sfree / stotal, f"{size(stotal - sfree)} of {size(stotal)}")
    d = shutil.disk_usage(os.path.expanduser("~"))
    row("disk", d.used / d.total, f"{size(d.free)} free")
    up = uptime()
    kv("uptime", f"{up // 86400}d {up % 86400 // 3600}h {up % 3600 // 60}m", w=8)
    say()
    head("Your apps using the most memory")
    tot = {}
    for pid, (name, _, mem) in processes().items():
        if not WIN:             # PSS splits shared memory fairly; plain RSS would count it many times
            m = re.search(r"^Pss:\s+(\d+)", slurp(f"/proc/{pid}/smaps_rollup"), re.M)
            mem = int(m[1]) * 1024 if m else 0
        tot[name] = tot.get(name, 0) + mem
    for n, r in sorted(tot.items(), key=lambda x: -x[1])[:6]:
        if r:
            kv(clean(n)[:18], size(r), w=20)


def system_name():
    import platform
    if WIN:
        v = sys.getwindowsversion()
        return f"Windows {'11' if v.build >= 22000 else '10'} (build {v.build})" if v.product_type == 1 else f"Windows Server (build {v.build})"
    m = re.search(r'^PRETTY_NAME="?([^"\n]+)', slurp("/etc/os-release"), re.M)
    return f"{m[1] if m else 'Linux'}, kernel {platform.release()}"


@tool("big", "Your PC", "biggest things in a folder", ("folder", "~"), alias=("du", "space"))
def t_big(path):
    path = os.path.realpath(os.path.expanduser(path))
    if not os.path.isdir(path):
        raise Fail("That folder doesn't exist.")
    head(path)
    names = [e.path for e in os.scandir(path) if not e.is_symlink()]
    with cf.ThreadPoolExecutor(4) as ex:
        rows = sorted(zip(ex.map(disk_use, names), names), reverse=True)
    for n, p in rows[:18]:
        say(f"  {fg(YELLOW, size(n).rjust(9))}  {bar(n / max(1, rows[0][0]), 16, ORANGE)}  "
            + fg(CREAM, clean(os.path.basename(p)) + ("/" if os.path.isdir(p) else "")))
    kv("total", size(sum(n for n, _ in rows)), GREEN, 8)


@tool("repos", "Your PC", "status of all my git repos", ("folder", "~"), alias=("git",))
def t_repos(root):
    root, found = os.path.realpath(os.path.expanduser(root)), []
    if not shutil.which("git"):
        raise Fail("This one needs git installed.")
    skip = {"node_modules", "target", "build", "dist", "vendor", "__pycache__"}
    for d, subs, files in os.walk(root):
        if ".git" in subs or ".git" in files:
            found.append(d)
        depth = d[len(root):].count(os.sep)
        subs[:] = [] if depth >= 4 else [s for s in subs if s not in skip and not s.startswith(".")]

    def check(d):
        try:
            r = subprocess.run(["git", "-c", "core.fsmonitor=false", "-C", d, "status", "--porcelain=v2", "--branch"],
                               capture_output=True, encoding="utf-8", errors="replace", timeout=20, creationflags=NO_WINDOW,
                               env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"})
        except subprocess.TimeoutExpired:
            return d, None
        return d, r.stdout if r.returncode == 0 else None
    head(f"{len(found)} repos under {root}")
    with cf.ThreadPoolExecutor(8) as ex:
        for d, out in ex.map(check, sorted(found)):
            name = clean(os.path.relpath(d, root))[:34].ljust(35)
            if out is None:
                say("  " + fg(DIM, "? " + name + "couldn't read"))
                continue
            br = re.search(r"^# branch\.head (.+)$", out, re.M)
            ab = re.search(r"^# branch\.ab \+(\d+) -(\d+)$", out, re.M)
            n = sum(1 for x in out.splitlines() if not x.startswith("#"))
            note = [fg(YELLOW, f"{n} changed")] if n else [fg(GREEN, "clean")]
            if ab and int(ab[1]):
                note.append(fg(CYAN, f"↑{ab[1]} to push"))
            if ab and int(ab[2]):
                note.append(fg(PURPLE, f"↓{ab[2]} to pull"))
            say(f"  {fg(YELLOW if n else GREEN, '●')} {fg(CREAM, name)}{fg(DIM, clean(br[1] if br else '?')[:16].ljust(17))}"
                + "  ".join(note))


# ───────────────────────────── GitHub ─────────────────────────────
GREENS = [(45, 44, 54), (14, 88, 48), (0, 125, 60), (40, 175, 75), (90, 225, 115)]
TOKEN_CACHE = []


def gh_token():
    """Your GitHub login, borrowed from the gh program. Only ever sent to api.github.com."""
    if not TOKEN_CACHE:
        t = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
        if not t:
            r = run(["gh", "auth", "token"])
            t = r.stdout.strip() if r and not r.returncode else ""
        TOKEN_CACHE.append(t)
    return TOKEN_CACHE[0]


def gh_api(path, body=None, missing="GitHub doesn't have that."):
    url = "https://api.github.com/" + path
    hs = {**UA, "Accept": "application/vnd.github+json"}
    if gh_token():
        hs["Authorization"] = "Bearer " + gh_token()
    data = json.dumps(body).encode() if body else None
    for _ in range(4):
        try:
            r = urllib.request.build_opener(NoRedirect).open(urllib.request.Request(url, data, hs), timeout=20)
        except urllib.error.HTTPError as e:
            r = e
        if r.status not in (301, 302, 307, 308):
            break
        url = r.headers.get("Location", "")         # a renamed repo; never carry the login elsewhere
        if not url.startswith("https://api.github.com/"):
            raise Fail("GitHub sent an unexpected redirect.")
    if r.status == 404:
        raise Fail(missing)
    if r.status == 401:
        raise Fail("GitHub didn't accept your login. Try: gh auth login")
    if r.status == 403 and r.headers.get("X-RateLimit-Remaining") != "0" and not r.headers.get("Retry-After"):
        raise Fail("GitHub says your login isn't allowed to see that.")
    if r.status in (403, 429):
        raise Fail("GitHub's hourly limit is used up." + ("" if gh_token() else " Signing in with  gh auth login  raises it a lot."))
    if r.status >= 400:
        raise Fail(f"GitHub answered with an error ({r.status}).")
    return json.loads(r.read())


def gh_who(name):
    """(username, is it you) from what was typed; blank means you."""
    name = name.strip().lstrip("@").rstrip("/").split("/")[-1]
    if name:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}", name):
            raise Fail("That isn't a valid GitHub username.")
        try:
            mine = gh_api("user")["login"] if gh_token() else ""
        except Fail:                            # a limited login can still look other people up
            mine = ""
        return name, name.lower() == mine.lower()
    if not gh_token():
        raise Fail("I don't know who you are yet. Sign in with  gh auth login  or type a username.")
    return gh_api("user")["login"], True


def gh_days(user):
    """[(date, count, level 0-4)] for the last year."""
    if gh_token():
        q = "query($u:String!){user(login:$u){contributionsCollection{contributionCalendar{weeks{contributionDays{date contributionCount contributionLevel}}}}}}"
        u = (gh_api("graphql", {"query": q, "variables": {"u": user}}).get("data") or {}).get("user")
        if u:
            lv = {"NONE": 0, "FIRST_QUARTILE": 1, "SECOND_QUARTILE": 2, "THIRD_QUARTILE": 3, "FOURTH_QUARTILE": 4}
            return [(d["date"], d["contributionCount"], lv.get(d["contributionLevel"], 0))
                    for w in u["contributionsCollection"]["contributionCalendar"]["weeks"] for d in w["contributionDays"]]
    status, _, r = fetch(f"https://github.com/users/{user}/contributions")      # the public graph, no login needed
    page = r.read(3_000_000).decode("utf-8", "replace") if status == 200 else ""
    tips = {i: int(n.replace(",", "")) for i, n in re.findall(r'<tool-tip[^>]*\bfor="([^"]+)"[^>]*>\s*([\d,]+) contribution', page)}
    days = []
    for td in re.findall(r"<td[^>]*data-date=[^>]*>", page):
        a = dict(re.findall(r'([\w-]+)="([^"]*)"', td))
        days.append((a["data-date"], tips.get(a.get("id"), 0), min(4, int(a.get("data-level", 0)))))
    return sorted(days)


def show_graph(days):
    if not days:
        return
    first = dt.date.fromisoformat(days[0][0])
    start = first - dt.timedelta(days=(first.weekday() + 1) % 7)        # weeks begin on Sunday
    grid = {}
    for d, n, lv in days:
        i = (dt.date.fromisoformat(d) - start).days
        grid[i // 7, i % 7] = lv
    weeks = max(w for w, _ in grid) + 1
    step = 2 if columns() - 8 >= weeks * 2 else 1
    lo = max(0, weeks - (columns() - 8) // step)
    months, last = [" "] * ((weeks - lo) * step + 4), None
    for w in range(lo, weeks):
        m = (start + dt.timedelta(days=w * 7)).strftime("%b")
        x = (w - lo) * step
        if m != last and (last is None or months[max(0, x - 1)] == " "):
            months[x:x + 3] = m
        last = m
    say("      " + fg(DIM, "".join(months).rstrip()))
    for y in range(7):
        say("  " + fg(DIM, ("", "Mon", "", "Wed", "", "Fri", "")[y].ljust(4))
            + "".join((fg(GREENS[grid[w, y]], "■") if (w, y) in grid else " ") + " " * (step - 1) for w in range(lo, weeks)))
    run_, best, cur = 0, 0, 0
    for _, n, _ in days:
        run_ = run_ + 1 if n else 0
        best = max(best, run_)
    for i, (_, n, _) in enumerate(reversed(days)):
        if n:
            cur += 1
        elif i:                                 # today can still be empty without ending a streak
            break
    top = max(days, key=lambda x: x[1])
    say("  " + fg(DIM, "    less ") + "".join(fg(c, "■ ") for c in GREENS) + fg(DIM, "more"))
    say()
    kv("this year", f"{sum(n for _, n, _ in days):,} contributions", GREEN)
    kv("streak", f"{cur} days now, {best} days best")
    if top[1]:
        kv("best day", f"{top[1]} on {stamp(dt.date.fromisoformat(top[0]), '%b %-d %Y')}")


def gh_ago(s):
    return ago(dt.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp() - time.time()) if s else "never"


def show_repos(repos):
    room = max(16, columns() - 58)
    for r in repos:
        tag = fg(YELLOW, "private") if r.get("private") else fg(DIM, "fork   ") if r.get("fork") else fg(GREEN, "public ")
        say(f"  {tag}  {fg(CREAM, clean(r['name'])[:28].ljust(29), True)}{fg(YELLOW, ('★ ' + format(r['stargazers_count'], ',')).ljust(10))}"
            f"{fg(CYAN, clean(r.get('language') or '-')[:12].ljust(13))}{fg(DIM, gh_ago(r.get('pushed_at')))}")
        if r.get("description"):
            say("           " + fg(DIM, clean(r["description"])[:room + 40]))


def gh_repos(user, me, limit=1000):
    out = []
    for page in range(1, limit // 100 + 1):
        got = gh_api(("user/repos?affiliation=owner&" if me else f"users/{user}/repos?") + f"sort=pushed&per_page=100&page={page}",
                     missing=f"There's no GitHub user called {user}.")
        out += got
        if len(got) < 100:
            break
    return out


@tool("github", "GitHub", "profile and contribution graph", ("username, blank for you", ""), alias=("gh", "contributions", "user"))
def t_github(name):
    user, me = gh_who(name)
    u = gh_api("users/" + user, missing=f"There's no GitHub user called {user}.")
    head(f"{u.get('name') or u['login']}  @{u['login']}")
    if u.get("bio"):
        say("  " + fg(DIM, clean(u["bio"])))
    kv("followers", f"{u['followers']:,}  (following {u['following']:,})")
    for k, lab in (("location", "from"), ("company", "works at"), ("blog", "website")):
        if u.get(k):
            kv(lab, u[k])
    kv("joined", gh_ago(u["created_at"]))
    say()
    if u.get("type") == "User":
        show_graph(gh_days(u["login"]))
        say()
    repos = gh_repos(user, me)
    own = [r for r in repos if not r.get("fork")]
    head(f"{len(repos)} repos, {sum(r['stargazers_count'] for r in own):,} stars" + (" (private ones only show to you)" if me else ""))
    langs = {}
    for r in own:
        if r.get("language"):
            langs[r["language"]] = langs.get(r["language"], 0) + 1
    if langs:
        kv("languages", ", ".join(f"{k} {n}" for k, n in sorted(langs.items(), key=lambda x: -x[1])[:6]))
    show_repos(sorted(own, key=lambda r: (-r["stargazers_count"], r["name"]))[:6])


@tool("ghrepos", "GitHub", "list all of someone's repos", ("username, blank for you", ""), alias=("myrepos",))
def t_ghrepos(name):
    user, me = gh_who(name)
    repos = gh_repos(user, me)
    head(f"{user}: {len(repos)} repos, newest first")
    show_repos(repos)


@tool("repo", "GitHub", "look up any repo", ("owner/name, or a link", None))
def t_repo(s):
    s = re.sub(r"^(https?://)?(www\.)?github\.com/|^git@github\.com:", "", s.strip())
    m = re.match(r"([A-Za-z0-9-]+)/([\w.-]+?)(\.git)?(?:[/?#].*)?$", s)
    if not m or m[2] in (".", ".."):
        raise Fail("Type it like  torvalds/linux  or paste a GitHub link.")
    path = f"repos/{m[1]}/{m[2]}"
    r = gh_api(path, missing="No repo there, or it's private and you can't see it.")
    head(r["full_name"])
    if r.get("description"):
        say("  " + fg(DIM, clean(r["description"])))
    kv("stars", f"{r['stargazers_count']:,}", YELLOW)
    kv("forks", f"{r['forks_count']:,}")
    kv("open issues", f"{r['open_issues_count']:,} (including pull requests)")
    kv("license", (r.get("license") or {}).get("name") or "none")
    kv("created", gh_ago(r["created_at"]))
    kv("last push", gh_ago(r["pushed_at"]))
    if r.get("homepage"):
        kv("website", r["homepage"])
    kv("link", r["html_url"], BLUE)

    def quiet(p):
        try:
            return gh_api(p)
        except (Fail, ValueError, OSError):
            return None
    with cf.ThreadPoolExecutor(4) as ex:
        langs, people, commits, rel = ex.map(quiet, (path + "/languages", path + "/contributors?per_page=8", path + "/commits?per_page=6", path + "/releases/latest"))
    if rel:
        kv("latest release", f"{rel['tag_name']}, {gh_ago(rel['published_at'])}", GREEN, 16)
    if langs:
        say()
        head("Languages")
        tot = sum(langs.values())
        for (k, n), c in zip(list(langs.items())[:6], (ORANGE, CYAN, PURPLE, GREEN, YELLOW, PINK)):
            say(f"  {fg(DIM, clean(k)[:14].ljust(15))}{bar(n / tot, 24, c)} {fg(c, f'{n / tot * 100:4.1f}%')}")
    if people:
        say()
        head("Top contributors")
        for p in people:
            kv(str(p.get("contributions", "")), p.get("login", "?"), w=8)
    if commits:
        say()
        head("Latest commits")
        for c in commits:
            say(f"  {fg(YELLOW, c['sha'][:7])}  {fg(CREAM, clean((c['commit']['message'].splitlines() or [''])[0])[:70])}  "
                f"{fg(DIM, clean(c['commit']['author']['name']) + ', ' + gh_ago(c['commit']['author']['date']))}")


@tool("ghfind", "GitHub", "search all of GitHub for repos", ("what to look for", None), alias=("ghsearch",))
def t_ghfind(q):
    d = gh_api("search/repositories?per_page=15&q=" + urllib.parse.quote(q))
    head(f"{d['total_count']:,} repos match")
    for r in d["items"]:
        r["name"] = r["full_name"]
    room = max(30, columns() - 14)
    for r in d["items"]:
        say(f"  {fg(YELLOW, ('★ ' + format(r['stargazers_count'], ',')).ljust(11))}{fg(CREAM, clean(r['name']), True)}  {fg(CYAN, clean(r.get('language') or ''))}")
        if r.get("description"):
            say("             " + fg(DIM, clean(r["description"])[:room]))


# ───────────────────────────── minecraft ─────────────────────────────
def varint(n):
    n, out = n & 0xFFFFFFFF, b""
    while True:
        b, n = n & 127, n >> 7
        out += bytes([b | (128 if n else 0)])
        if not n:
            return out


def read_varint(f):
    n = 0
    for i in range(5):
        b = f.read(1)
        if not b:
            raise Fail("The server hung up. It may not be a Java Edition server.")
        n |= (b[0] & 127) << 7 * i
        if not b[0] & 128:
            return n
    raise Fail("The server sent something that isn't Minecraft.")


def motd(o):
    if isinstance(o, dict):
        return str(o.get("text", "")) + motd(o.get("extra", []))
    if isinstance(o, list):
        return "".join(map(motd, o))
    return str(o)


@tool("mc", "Minecraft", "server status, players, latency", ("server", None), alias=("minecraft", "server"))
def t_mc(server):
    m = re.fullmatch(r"(.+?):(\d+)", server.strip())
    host, port = host_of(m[1] if m else server), number(m[2], "Port", 1, 65535) if m else 25565
    name = host
    if not m:
        srv = dig("_minecraft._tcp." + host, "SRV")
        if srv and len(srv[0].split()) == 4:
            port, host = int(srv[0].split()[2]), host_of(srv[0].split()[3])
    with socket.create_connection((host, port), 6) as s, s.makefile("rb") as f:
        h = name.encode()
        for body in (b"\0" + varint(767) + varint(len(h)) + h + struct.pack(">H", port) + b"\1", b"\0"):
            s.sendall(varint(len(body)) + body)
        read_varint(f)
        read_varint(f)
        n = read_varint(f)
        if n > 2_000_000:
            raise Fail("The server's reply was unreasonably big.")
        try:
            data = json.loads(f.read(n))
        except ValueError:
            raise Fail("The server's reply wasn't readable.")
        ms = None
        try:
            t0 = time.perf_counter()
            s.sendall(b"\x09\x01" + b"\0" * 8)
            if f.read(1):
                ms = (time.perf_counter() - t0) * 1000
        except OSError:
            pass
    head(f"{name}  online")
    for line in re.sub("§.", "", motd(data.get("description", ""))).splitlines():
        if line.strip():
            say("  " + fg(GREEN, clean(line.strip())))
    p = data.get("players") or {}
    kv("players", f"{p.get('online', '?')} / {p.get('max', '?')}")
    kv("version", re.sub("§.", "", str((data.get("version") or {}).get("name", "?"))))
    if ms is not None:
        kv("latency", f"{ms:.0f} ms", GREEN if ms < 80 else YELLOW)
    kv("address", f"{host}:{port}", DIM)
    names = [re.sub("§.", "", str(x.get("name", ""))) for x in p.get("sample") or []]
    if names:
        kv("on now", ", ".join(names))


# ───────────────────────────── power tools ─────────────────────────────
@tool("trace", "Network", "every hop between you and a host", ("host", None), alias=("traceroute",))
def t_trace(host):
    host = host_of(host)
    ip = resolve(host)
    if ":" in ip:
        raise Fail("Trace only works with IPv4 addresses for now.")
    if not WIN and not shutil.which("ping"):
        raise Fail("Trace needs the ping program. It's usually in a package called iputils or iputils-ping.")
    head(f"Route to {host} ({ip})")

    def hop(ttl):
        addr, ms, end = ping_once(ip, ttl)
        if addr and ms is None:
            ms = ping_once(addr)[1]
        ptr = dig(".".join(reversed(addr.split("."))) + ".in-addr.arpa", "PTR") if addr and "." in addr else []
        return addr, ms, end, clean(ptr[0].rstrip(".")) if ptr else ""
    with cf.ThreadPoolExecutor(8) as ex:
        for lo in range(1, 31, 8):
            for ttl, (addr, ms, end, name) in enumerate(ex.map(hop, range(lo, min(lo + 8, 31))), lo):
                c = DIM if ms is None else GREEN if ms < 50 else YELLOW if ms < 120 else RED
                t = "       ?   " if ms is None else f"{ms:8.1f} ms"
                say(f"  {fg(DIM, str(ttl).rjust(2))} {fg(c, t)}  {fg(CREAM, (addr or 'no reply').ljust(17))}{fg(DIM, name)}")
                if end:
                    return
    say(fg(YELLOW, "  Never got a reply from the host itself. It may block ping."))


@tool("lan", "Network", "every device on my network", alias=("devices", "wifi"))
def t_lan():
    me = home_network()
    if not me:
        raise Fail("You're not connected to a network.")
    dev, mine, bits, gw = me
    net = ipaddress.ip_network(f"{mine}/{max(23, bits)}", strict=False)
    if not net.is_private:
        raise Fail("This connection isn't a private home network, so I won't scan it.")
    head(f"Devices on {net} ({dev})")
    with cf.ThreadPoolExecutor(64) as ex:
        hosts = list(map(str, net.hosts()))
        up = {ip for ip, r in zip(hosts, ex.map(ping_once, hosts)) if r[2]} | {mine}
    mac = neighbours()
    ips = sorted(up | {i for i in mac if ipaddress.ip_address(i) in net}, key=ipaddress.ip_address)

    def rname(ip):
        try:
            return socket.gethostbyaddr(ip)[0]
        except OSError:
            return ""
    with cf.ThreadPoolExecutor(32) as ex:
        for ip, name in zip(ips, ex.map(rname, ips)):
            tag = "this PC" if ip == mine else "router" if ip == gw else ""
            say(f"  {fg(GREEN, '●')} {fg(CREAM, ip.ljust(16), True)}{fg(DIM, mac.get(ip, '').ljust(19))}{fg(CYAN, clean(name) or '-')}  {fg(YELLOW, tag)}")
    say(fg(DIM, f"  {len(ips)} devices"))


@tool("scan", "Network", "deep port scan with versions", ("host", None), ("ports, like 1-65535", "top 1000"), alias=("nmap",))
def t_scan(host, ports):
    import xml.etree.ElementTree as ET
    host, ports = host_of(host), ports.strip()
    if ports != "top 1000" and not re.fullmatch(r"\d{1,5}(-\d{1,5})?(,\d{1,5}(-\d{1,5})?)*", ports):
        raise Fail("Ports look like 80, 1-1000, or 22,80,443")
    head(f"Scanning {host} ({ports})")
    say(fg(DIM, "  Can take a minute or two. Only scan things you own or may test."))
    nmap = shutil.which("nmap") or shutil.which("nmap", path=os.path.expandvars(r"%ProgramFiles(x86)%\Nmap;%ProgramFiles%\Nmap") if WIN else "")
    n = 0
    if nmap:
        pick = ["--top-ports", "1000"] if ports == "top 1000" else ["-p", ports]
        r = run([nmap, "-Pn", "-sV", "--version-light", "-T4", "--open", *pick, *(["-6"] if ":" in host else []), "-oX", "-", host])
        if r.returncode:
            raise Fail(clean(r.stderr.strip() or "nmap failed"))
        for p in ET.fromstring(r.stdout).iter("port"):
            s, n = p.find("service"), n + 1
            g = (lambda k: s.get(k, "") if s is not None else "")
            say(f"  {fg(GREEN, '●')} {fg(CREAM, p.get('portid').ljust(7), True)}{fg(CYAN, clean(g('name')).ljust(16))}"
                + fg(DIM, clean(" ".join(filter(None, (g("product"), g("version"), g("extrainfo")))))))
    else:
        say(fg(DIM, "  nmap isn't installed, so this is kit's own simpler scan."))
        ip, want = resolve(host), set(PORTS) | set(range(1, 1025))
        if ports != "top 1000":
            want = set()
            for part in ports.split(","):
                a, _, b = part.partition("-")
                want.update(range(max(1, int(a)), min(65535, int(b or a)) + 1))

        def probe(p):
            try:
                with socket.create_connection((ip, p), 1.5) as s:
                    s.settimeout(1)
                    try:
                        return s.recv(120).decode("utf-8", "replace").strip().split("\n")[0]
                    except OSError:
                        return ""
            except OSError:
                return None
        want = sorted(want)
        with cf.ThreadPoolExecutor(200) as ex:
            for p, hello in zip(want, ex.map(probe, want)):
                if hello is not None:
                    n += 1
                    say(f"  {fg(GREEN, '●')} {fg(CREAM, str(p).ljust(7), True)}{fg(CYAN, PORTS.get(p, '?').ljust(16))}{fg(DIM, clean(hello))}")
    say(fg(DIM, f"  {n} open"))


def spf_dmarc(d):
    join = lambda rows: ["".join(re.findall(r'"((?:[^"\\]|\\.)*)"', r)) for r in rows]
    spf = next((x for x in join(dig(d, "TXT")) if x.lower().startswith("v=spf1")), None)
    dm = next((x for x in join(dig("_dmarc." + d, "TXT")) if x.lower().startswith("v=dmarc1")), None)
    return spf, dm


@tool("email", "Websites", "can people fake mail from a domain?", ("domain", None), alias=("spf", "dmarc"))
def t_email(domain):
    d = host_of(domain)
    head(f"Email setup for {d}")
    mx, (spf, dm) = dig(d, "MX"), spf_dmarc(d)
    kv("mail goes to", ", ".join(mx) or "nowhere (no MX)", CREAM if mx else YELLOW)
    kv("SPF", spf or "missing", GREEN if spf else RED)
    kv("DMARC", dm or "missing", GREEN if dm else RED)
    sels = ["google", "default", "selector1", "selector2", "k1", "s1", "s2", "mail", "dkim", "resend"]
    with cf.ThreadPoolExecutor(10) as ex:
        found = [s for s, r in zip(sels, ex.map(lambda s: dig(f"{s}._domainkey.{d}", "TXT"), sels)) if r]
    kv("DKIM", "found: " + ", ".join(found) if found else "none under common names (may still exist)", GREEN if found else DIM)
    pol = re.search(r"\bp=(\w+)", dm or "")
    pol = pol[1].lower() if pol else "none"
    kv("verdict", {"reject": "Fakes get rejected. Strong.", "quarantine": "Fakes go to spam. Good."}
       .get(pol, "Fakes can get through. Add a DMARC policy of quarantine or reject."), GREEN if pol in ("reject", "quarantine") else RED)


@tool("subs", "Websites", "find subdomains from public records", ("domain", None), alias=("subdomains",))
def t_subs(domain):
    d, names = host_of(domain), set()
    head(f"Subdomains of {d}")
    q = urllib.parse.quote(d)
    for url, get in ((f"https://crt.sh/?q=%25.{q}&output=json", lambda r: r["name_value"].split("\n")),
                     (f"https://api.certspotter.com/v1/issuances?domain={q}&include_subdomains=true&expand=dns_names", lambda r: r["dns_names"])):
        try:
            status, _, r = fetch(url, timeout=25)
            if status == 200:
                for row in json.loads(r.read(60_000_000)):
                    names.update(n.lower().removeprefix("*.") for n in get(row))
        except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
            pass
        if names:
            break
    names = sorted(n for n in names if n.endswith("." + d) and re.fullmatch(r"[a-z0-9_.-]+", n))
    if not names:
        raise Fail("Nothing found, or the certificate log sites are busy. Try again in a minute.")

    def look(n):
        try:
            return socket.gethostbyname(n)
        except OSError:
            return None
    with cf.ThreadPoolExecutor(32) as ex:
        rows = list(zip(names[:400], ex.map(look, names[:400])))
    for n, ip in sorted(rows, key=lambda x: x[1] is None):
        say(f"  {fg(GREEN if ip else FAINT, '●')} {fg(CREAM if ip else DIM, n.ljust(42))} {fg(DIM, ip or 'not live')}")
    say(fg(DIM, f"  {sum(1 for _, i in rows if i)} live of {len(names)} found"))


@tool("audit", "Websites", "full site checkup with a grade", ("site", None), alias=("check", "report"))
def t_audit(site):
    h, good, total = host_of(site), 0, 0
    head(f"Audit of {h}")

    def check(ok, name, note="", weight=1):
        nonlocal good, total
        total, good = total + weight, good + weight * bool(ok)
        say("  " + (fg(GREEN, "✓ ") if ok else fg(RED, "✗ ")) + fg(CREAM, name.ljust(28)) + fg(DIM, clean(note)))
    try:
        c, ver, _ = cert_info(h)
        left = cert_left(c)
        check(True, "Valid certificate", ver, 3)
        check(left > 14 * 86400, "Certificate not expiring", ago(left))
    except ssl.SSLError as e:
        check(False, "Valid certificate", getattr(e, "verify_message", "") or "TLS failed", 3)
    except socket.gaierror:
        raise
    except OSError:
        check(False, "Valid certificate", "nothing on port 443", 3)
    try:
        st, hd, _ = fetch("http://" + h, follow=False)
        check(hd.get("Location", "").startswith("https://"), "Sends http to https", f"HTTP {st}", 2)
    except OSError:
        check(True, "Sends http to https", "plain http is closed", 2)
    t0 = time.time()
    st, hd, r = fetch("https://" + h)
    ms = (time.time() - t0) * 1000
    check(st < 400, "Loads", f"HTTP {st}", 3)
    check(ms < 800, "Responds quickly", f"{ms:.0f} ms")
    csp = hd.get("Content-Security-Policy", "")
    for k, ok, w in (("Strict-Transport-Security", hd.get("Strict-Transport-Security"), 2), ("Content-Security-Policy", csp, 2),
                     ("X-Content-Type-Options", hd.get("X-Content-Type-Options"), 1),
                     ("Clickjacking protection", hd.get("X-Frame-Options") or "frame-ancestors" in csp, 1),
                     ("Referrer-Policy", hd.get("Referrer-Policy"), 1)):
        check(ok, k, "" if ok else "missing", w)
    bad = [x.split("=")[0] for x in hd.get_all("Set-Cookie") or [] if "secure" not in x.lower()]
    check(not bad, "Cookies are secure", ", ".join(bad[:4]))
    leak = " ".join(hd.get(k, "") for k in ("Server", "X-Powered-By"))
    check(not re.search(r"\d+\.\d+", leak), "Hides software versions", leak.strip())
    d = h.removeprefix("www.")
    spf, dm = spf_dmarc(d)
    check(spf, "SPF (email)", "" if spf else "missing")
    check(dm and "p=none" not in dm.replace(" ", ""), "DMARC enforced (email)", "" if dm else "missing")
    pct = good / total * 100
    g, c = next((g, c) for n, g, c in ((95, "A+", GREEN), (87, "A", GREEN), (75, "B", GREEN), (60, "C", YELLOW), (45, "D", YELLOW), (0, "F", RED)) if pct >= n)
    say()
    say("  " + fg(c, f"GRADE {g}", True) + "  " + bar(pct / 100, 30, c) + fg(DIM, f"  {pct:.0f}%"))


@tool("http", "Dev", "send any API request", ("url", None), ("method", "GET"),
      ("headers, like A: 1 | B: 2", ""), ("body, or @file", ""), alias=("api", "request"))
def t_http(url, method, headers, body):
    url, method, hs = url_of(url), method.strip().upper(), dict(UA)
    if not re.fullmatch(r"[A-Z]{1,16}", method):
        raise Fail("Method should be GET, POST, PUT, PATCH, DELETE...")
    for x in filter(str.strip, headers.split("|")):
        k, sep, v = x.partition(":")
        if not sep:
            raise Fail("Headers look like  Name: value | Other: value")
        hs[k.strip()] = v.strip()
    data = text_or_file(body).encode() if body else None
    if data and "content-type" not in map(str.lower, hs):
        try:
            json.loads(data)
            hs["Content-Type"] = "application/json"
        except ValueError:
            hs["Content-Type"] = "text/plain; charset=utf-8"
    t0 = time.time()
    try:
        r = urllib.request.build_opener(NoRedirect).open(urllib.request.Request(url, data, hs, method=method), timeout=30)
    except urllib.error.HTTPError as e:
        r = e
    raw = r.read(5_000_000)
    say(f"{fg(code_color(r.status), f'{r.status} {clean(r.reason)}', True)}  {fg(DIM, f'{(time.time() - t0) * 1000:.0f} ms, {size(len(raw))}')}")
    for k, v in r.headers.items():
        say("  " + fg(BLUE, clean(k)) + fg(DIM, ": " + clean(v)[:200]))
    say()
    text = raw.decode(r.headers.get_content_charset() or "utf-8", "replace") if raw else ""
    try:
        say(paint_json(json.loads(text)))
    except (ValueError, RecursionError):
        for line in text.splitlines()[:400]:
            say(clean(line))


@tool("find", "Dev", "search text inside files", ("text", None), ("folder", "."), alias=("grep", "search"))
def t_find(text, folder):
    folder = os.path.realpath(os.path.expanduser(folder))
    if not os.path.isdir(folder):
        raise Fail("That folder doesn't exist.")
    skip = {".git", "node_modules", "target", "dist", "build", ".cache", "__pycache__"}
    n, pat, raw = 0, re.compile("(" + re.escape(text) + ")", re.I), re.compile(re.escape(text.encode()), re.I)
    for d, subs, files in os.walk(folder):
        subs[:] = sorted(s for s in subs if s not in skip)
        for name in sorted(files):
            path = os.path.join(d, name)
            try:
                if not os.path.isfile(path) or os.path.getsize(path) > 50_000_000:
                    continue
                with open(path, "rb") as f:
                    data = f.read(4096)
                    if b"\0" in data:           # not a text file
                        continue
                    data += f.read()
            except OSError:
                continue
            if text.isascii() and not raw.search(data):
                continue
            shown = False
            for num, line in enumerate(data.decode("utf-8", "replace").splitlines(), 1):
                m = pat.search(line)
                if not m:
                    continue
                if not shown:
                    shown = True
                    say(fg(BLUE, clean(os.path.relpath(path, folder)), True))
                line = line[max(0, m.start() - 60):m.start() + 160].strip()
                say(fg(DIM, str(num).rjust(6)) + "  " + "".join(fg(ORANGE, clean(x), True) if i % 2 else clean(x) for i, x in enumerate(pat.split(line))))
                n += 1
                if n >= 500:
                    say(fg(DIM, "  500 matches, stopping there"))
                    return
    if not n:
        raise Fail("No matches.")
    say(fg(DIM, f"  {n} matches"))


@tool("serve", "Dev", "share a folder over Wi-Fi, secret link", ("folder", None), ("port", "8099"), alias=("share",))
def t_serve(folder, port):
    import functools, http.server
    folder, port = os.path.realpath(os.path.expanduser(folder)), number(port, "Port", 1024, 65535)
    if not os.path.isdir(folder):
        raise Fail("That folder doesn't exist.")
    key = secrets.token_urlsafe(9)

    class H(http.server.SimpleHTTPRequestHandler):
        def send_head(self):
            pre, _, rest = self.path.lstrip("/").partition("/")
            if not secrets.compare_digest(pre.encode(), key.encode()):
                return self.send_error(404)
            self.path = "/" + rest
            real = os.path.realpath(self.translate_path(self.path))
            try:
                inside = os.path.commonpath([real, folder]) == folder
            except ValueError:                  # another drive
                inside = False
            if not inside:                      # no links out of the folder
                return self.send_error(404)
            if os.path.isdir(real) and not self.path.split("?")[0].endswith("/"):
                self.send_response(301)
                self.send_header("Location", f"/{key}{self.path}/")
                self.send_header("Content-Length", "0")
                return self.end_headers()
            return super().send_head()

        def log_message(self, f, *a):
            say(f"  {fg(DIM, clock())}  {fg(CYAN, self.client_address[0])}  {clean((f % a).replace(key, '***'))}")
    srv = http.server.ThreadingHTTPServer(("0.0.0.0", port), functools.partial(H, directory=folder))
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("1.1.1.1", 53))
            ip = s.getsockname()[0]
        except OSError:
            ip = "127.0.0.1"
    head(f"Sharing {folder}")
    say("  " + fg(GREEN, f"http://{ip}:{port}/{key}/", True))
    say(fg(DIM, "  Anyone on your network with that link can read this folder until you stop."))
    srv.serve_forever()


@tool("dash", "Your PC", "live system dashboard", alias=("top", "live", "monitor"))
def t_dash():
    spark = lambda xs, top, c: fg(c, "".join("▁▂▃▄▅▆▇█"[min(7, int(x / max(top, 1e-9) * 7.99))] for x in xs))
    hot = lambda x: GREEN if x < .6 else YELLOW if x < .85 else RED
    room, hist = max(12, min(60, columns() - 34)), [[], [], [], []]
    a, na, pa, ta = cpu_times(), net_bytes(), processes(), time.time()
    while True:
        time.sleep(1)
        b, nb, pb, tb = cpu_times(), net_bytes(), processes(), time.time()
        use = [1 - (i2 - i1) / max(1, t2 - t1) for (t1, i1), (t2, i2) in zip(a, b)]
        total, avail, _, _ = memory()
        ram = 1 - avail / total
        for h, v in zip(hist, (use[0], ram, (nb[0] - na[0]) / (tb - ta), (nb[1] - na[1]) / (tb - ta))):
            h.append(v)
            del h[:-room]
        tc, down, up = cpu_temp(), max(0, hist[2][-1]), max(0, hist[3][-1])
        L = [fg(ORANGE, "▌ ", True) + fg(CREAM, f"Live  {clock()}", True) + (fg(hot(tc / 100), f"   CPU {tc:.0f}°C") if tc else ""), ""]
        L.append(f"  {fg(DIM, 'CPU ')} {fg(hot(use[0]), f'{use[0] * 100:9.0f}%  ')} {spark(hist[0], 1, hot(use[0]))}")
        L.append(f"  {fg(DIM, 'RAM ')} {fg(hot(ram), f'{ram * 100:9.0f}%  ')} {spark(hist[1], 1, hot(ram))}")
        L.append(f"  {fg(DIM, 'down')} {fg(CYAN, (size(down) + '/s').rjust(12))} {spark([max(0, x) for x in hist[2]], max(hist[2] + [1e5]), CYAN)}")
        L.append(f"  {fg(DIM, 'up  ')} {fg(PURPLE, (size(up) + '/s').rjust(12))} {spark([max(0, x) for x in hist[3]], max(hist[3] + [1e5]), PURPLE)}")
        L += ["  " + fg(DIM, "core") + " " * 14 + "".join(fg(hot(u), "▁▂▃▄▅▆▇█"[max(0, min(7, int(u * 8)))]) for u in use[1:]), "",
              "  " + fg(DIM, "PID".ljust(9) + "APP".ljust(20) + "CPU".rjust(6) + "RAM".rjust(12))]
        busy = sorted(((pb[p][1] - pa[p][1]) / (tb - ta), p) for p in pb if p in pa)[::-1][:8]
        for u, p in busy:
            L.append("  " + fg(DIM, str(p).ljust(9)) + fg(CREAM, clean(pb[p][0])[:18].ljust(20)) + fg(hot(u), f"{u * 100:5.0f}%") + fg(DIM, size(pb[p][2]).rjust(12)))
        frame = "\n".join(L) + "\n"
        sys.stdout.write("\f\n" + frame if CHILD else "\x1b[H\x1b[2J" + frame if sys.stdout.isatty() else frame)
        sys.stdout.flush()
        if not CHILD and not sys.stdout.isatty():
            return
        a, na, pa, ta = b, nb, pb, tb


@tool("junk", "Your PC", "space I could free up (deletes nothing)", alias=("clean", "cleanup"))
def t_junk():
    home = os.path.expanduser("~")
    head("Space you could free")
    if WIN:
        local, root = os.environ.get("LOCALAPPDATA", home), os.environ.get("SystemRoot", r"C:\Windows")
        drive = os.path.splitdrive(root)[0] + "\\"
        spots = [("temp files", tempfile.gettempdir(), "Settings > System > Storage"),
                 ("Windows temp files", root + r"\Temp", "Settings > System > Storage"),
                 ("update downloads", root + r"\SoftwareDistribution\Download", "Settings > System > Storage"),
                 ("old Windows version", drive + "Windows.old", "Settings > System > Storage"),
                 ("recycle bin", drive + "$Recycle.Bin", "empty the Recycle Bin"),
                 ("npm cache", local + r"\npm-cache", "npm cache clean --force"),
                 ("pip cache", local + r"\pip\Cache", "pip cache purge")]
    else:
        spots = [("app caches", f"{home}/.cache", "clear per app; close apps first"),
                 ("trash", f"{home}/.local/share/Trash", "empty the Trash"),
                 ("system logs", "/var/log/journal", "sudo journalctl --vacuum-size=200M"),
                 ("npm cache", f"{home}/.npm", "npm cache clean --force"),
                 *(("package downloads", p, how) for p, how in (
                     ("/var/cache/pacman/pkg", "sudo pacman -Sc"), ("/var/cache/apt/archives", "sudo apt clean"),
                     ("/var/cache/dnf", "sudo dnf clean all"), ("/var/cache/libdnf5", "sudo dnf clean all"),
                     ("/var/cache/zypp", "sudo zypper clean --all"), ("/var/cache/apk", "sudo apk cache clean"),
                     ("/var/cache/xbps", "sudo xbps-remove -O"), ("/var/cache/distfiles", "sudo eclean distfiles")))]
    spots += [("cargo downloads", os.path.join(home, ".cargo", "registry"), "re-downloads when needed"),
              ("gradle cache", os.path.join(home, ".gradle", "caches"), "re-downloads when needed")]
    for d, subs, files in os.walk(home):
        rel = os.path.relpath(d, home)
        if "node_modules" in subs:
            spots.append((os.path.join(rel, "node_modules"), os.path.join(d, "node_modules"), "npm install brings it back"))
        if "target" in subs and "Cargo.toml" in files:
            spots.append((os.path.join(rel, "target"), os.path.join(d, "target"), "cargo clean"))
        subs[:] = [] if rel.count(os.sep) >= 4 else [s for s in subs if not s.startswith(".") and s not in ("node_modules", "target", "AppData")]
    spots = [s for s in spots if os.path.isdir(s[1])]
    with cf.ThreadPoolExecutor(4) as ex:
        rows = sorted(((n, s) for s, n in zip(spots, ex.map(lambda s: disk_use(s[1]), spots)) if n > 20e6), key=lambda x: -x[0])
    for n, (name, _, how) in rows[:25]:
        say(f"  {fg(YELLOW, size(n).rjust(9))}  {fg(CREAM, clean(name)[-40:].ljust(41))}{fg(DIM, how)}")
    kv("total", size(sum(n for n, _ in rows)), GREEN, 8)
    say(fg(DIM, "  Nothing was deleted."))


@tool("health", "Your PC", "failed services and system errors", alias=("logs", "errors"))
def t_health():
    bad, seen = [], {}

    def note(who, msg):
        k = str(who), re.sub(r"0x[0-9a-f]+|\d+", "#", (msg.strip().splitlines() or [""])[0])[:160]
        seen[k] = seen.get(k, 0) + 1
    if WIN:
        bad = [(r["Name"], r["DisplayName"]) for r in powershell(
            "ConvertTo-Json -Compress @(Get-CimInstance Win32_Service | Where-Object {$_.StartMode -eq 'Auto' -and $_.State -eq 'Stopped' "
            "-and $_.ExitCode -notin 0,1077} | Select-Object Name,DisplayName)")]
        for r in powershell("ConvertTo-Json -Compress @(Get-WinEvent -MaxEvents 500 -ErrorAction SilentlyContinue -FilterHashtable "
                            "@{LogName='System','Application'; Level=1,2; StartTime=(Get-Date).AddDays(-2)} | Select-Object ProviderName,Message)"):
            note(r.get("ProviderName"), r.get("Message") or "")
        since = "Errors in the last 2 days"
    else:
        since = "Errors since boot"
        for scope in ([], ["--user"]):
            r = run(["systemctl", *scope, "--failed", "--no-legend", "--plain"])
            bad += [(x.split()[0], x.split(None, 4)[-1]) for x in r.stdout.splitlines() if x.strip()] if r else []
        if not shutil.which("systemctl"):
            r = run(["rc-status", "--crashed"])         # OpenRC: Alpine, Gentoo, Artix
            bad += [(x.split()[0], "crashed") for x in r.stdout.splitlines() if x.strip()] if r else []
        r = run(["journalctl", "-b", "-p", "3", "-q", "--no-pager", "-o", "json", "-n", "3000"])
        for line in r.stdout.splitlines() if r else []:
            try:
                j = json.loads(line)
            except ValueError:
                continue
            if isinstance(j.get("MESSAGE"), str):
                note(j.get("SYSLOG_IDENTIFIER", "?"), j["MESSAGE"])
        if r is None:
            r = run(["dmesg", "-l", "err,crit,alert,emerg"])
            if r is None or r.returncode:
                since = None
            else:
                for line in r.stdout.splitlines():
                    note("kernel", re.sub(r"^\[[^\]]*\]\s*", "", line))
    head("Failed services")
    for name, what in bad:
        say(f"  {fg(RED, '✗')} {fg(CREAM, clean(name))}  {fg(DIM, clean(what))}")
    if not bad:
        say(fg(GREEN, "  ✓ none"))
    say()
    head(since or "Errors")
    for (who, msg), n in sorted(seen.items(), key=lambda x: -x[1])[:15]:
        say(f"  {fg(YELLOW, f'{n}x'.rjust(6))}  {fg(CYAN, clean(who))}  {fg(DIM, clean(msg))}")
    if not since:
        say(fg(YELLOW, "  This system won't show its log without admin rights."))
    elif not seen:
        say(fg(GREEN, "  ✓ none"))


@tool("pet", "Fun", "hang out with the mascot")
def t_pet():
    TUI(pet=True).run()


# ───────────────────────────── AGENT banner ─────────────────────────────
BANNER = """\
 █████╗  ██████╗ ███████╗███╗   ██╗████████╗
██╔══██╗██╔════╝ ██╔════╝████╗  ██║╚══██╔══╝
███████║██║  ███╗█████╗  ██╔██╗ ██║   ██║
██╔══██║██║   ██║██╔══╝  ██║╚██╗██║   ██║
██║  ██║╚██████╔╝███████╗██║ ╚████║   ██║
╚═╝  ╚═╝ ╚═════╝ ╚══════╝╚═╝  ╚═══╝   ╚═╝""".splitlines()
BANNER = [r.ljust(44) for r in BANNER]
FLOW = [(255, 120, 80), (255, 200, 150), (200, 90, 60), (255, 235, 215)]


def flow(t):
    t = t % 1 * len(FLOW)
    i = int(t)
    return mix(FLOW[i], FLOW[(i + 1) % len(FLOW)], t - i)


def banner(t, reveal=1.0):
    """AGENT in ember orange with a light sweep and glitches. reveal<1 = decoding intro."""
    glitch = reveal >= 1 and t % 6 < 0.22
    sweep, rows = (t * 34) % 110 - 12, []
    for y, r in enumerate(BANNER):
        out = ""
        shift = random.choice((-2, -1, 1, 2)) if glitch and random.random() < .5 else 0
        for x in range(44):
            ch = r[(x + shift) % 44]
            if reveal < 1 and (x * 7 + y * 13) % 44 / 44 > reveal * 1.3 - .3 * x / 44:
                ch = random.choice("01░▒▓╳#$%&<>/\\") if random.random() < .55 else " "
                out += fg(mix((90, 45, 30), (255, 170, 120), random.random()), ch)
                continue
            if ch == " ":
                out += ch
                continue
            c = mix((255, 176, 128), (196, 84, 50), y / 5)
            if ch != "█":
                c = mix(c, (20, 14, 16), .6)
            c = mix(c, (255, 255, 255), max(0, 1 - abs(x + y * 1.6 - sweep) / 5) * .85)
            out += fg(c, ch, ch == "█")
        rows.append(out)
    return rows


# ───────────────────────────── mascot ─────────────────────────────
PW, PH = 30, 24          # canvas in pixels; two pixels per terminal row
BODY, SHADE, EYE = ORANGE, (180, 92, 64), (28, 22, 24)
HATS = [("none", 1), ("party hat", 2), ("cap", 3), ("top hat", 5), ("wizard hat", 7), ("crown", 10)]
TRICKS = {"w": "wave", "j": "jump", "f": "flip", "d": "dance", "p": "love", "e": "eat",
          "l": "lift", "r": "run", "z": "sleep", "c": "party", "g": "ghost",
          "k": "coffee", "s": "skate", "u": "guitar", "m": "magic", "b": "hoops", "i": "fish", "o": "rocket",
          "n": "snow", "y": "spin", "v": "shades", "a": "rage", "t": "balloon"}
TRICK_NAMES = {"love": "pet it", "eat": "give cookie", "lift": "lift weights", "sleep": "nap time", "flip": "backflip",
               "skate": "skateboard", "hoops": "basketball", "fish": "go fishing", "snow": "snow day", "shades": "be cool"}
QUIPS = {
    "idle": ["what are we fixing?", "ready when you are", "type to search", "press tab, I do tricks", "all systems comfy"],
    "typing": ["ooh, what's that", "looking...", "go on..."],
    "hello": ["hey! welcome back"], "wave": ["hi hi hi"], "jump": ["boing"], "flip": ["nailed it"],
    "dance": ["this is my song"], "love": ["aww, thanks"], "eat": ["cookie accepted"], "lift": ["one more rep"],
    "run": ["cardio day"], "sleep": ["zzz..."], "party": ["WOOO"], "ghost": ["boo"], "wake": ["I'm up! I'm up!"],
    "Network": ["sending packets...", "come back, packet!"], "Websites": ["inspecting...", "hmm, interesting"],
    "Dev": ["compiling thoughts...", "typing very fast"], "Your PC": ["checking the machine", "hard hat on"],
    "Minecraft": ["mining for answers", "never dig straight down"], "Fun": ["yay"], "GitHub": ["watering the graph", "green squares!", "git blame says you"],
    "happy": ["done!", "easy", "got it"], "sad": ["that didn't work", "oof. try again?"],
    "levelup": ["LEVEL UP!"], "coffee": ["ahh, fuel", "cup number six"], "skate": ["do a kickflip!"],
    "guitar": ["this next one's new"], "magic": ["is this your card?", "abracadabra"], "hoops": ["nothing but net"],
    "fish": ["shhh. almost..."], "rocket": ["to the moon"], "snow": ["snow day!"], "spin": ["wheeeee"],
    "shades": ["deal with it"], "rage": ["WHO WROTE THIS"], "balloon": ["bye, ground"],
    "code": ["in the zone", "it works on my machine", "who needs docs", "one more semicolon", "shipping it"],
}


class Mascot:
    def __init__(self):
        self.path = os.path.join(folder_for("data"), "state.json")
        self.xp, self.hat = 0, 0
        try:
            with open(self.path) as f:
                d = json.load(f)
            self.xp, self.hat = max(0, int(d["xp"])), int(d["hat"]) % len(HATS)
        except (OSError, ValueError, KeyError, TypeError):
            pass
        self.base, self.tapped = "idle", 0
        self.next_trick = time.time() + 12
        self.play("hello", 2.5)

    @property
    def level(self):
        return 1 + int(math.sqrt(self.xp / 3))

    def save(self):
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(self.path + ".tmp", "w") as f:
                json.dump({"xp": self.xp, "hat": self.hat}, f)
            os.replace(self.path + ".tmp", self.path)
        except OSError:
            pass

    def gain(self):
        old = self.level
        self.xp += 1
        self.save()
        return self.level > old

    def next_hat(self):
        have = [i for i, (_, lv) in enumerate(HATS) if lv <= self.level]
        self.hat = have[(have.index(self.hat) + 1) % len(have)] if self.hat in have else 0
        self.save()
        locked = [h for h in HATS if h[1] > self.level]
        self.quip = HATS[self.hat][0] + (f" · {locked[0][0]} at Lv {locked[0][1]}" if locked else "")

    def play(self, state, secs=None):
        self.state, self.t0 = state, time.time()
        self.until = self.t0 + secs if secs else None
        self.quip = random.choice(QUIPS[state])

    def settle(self, base):
        """Set what the mascot does when no one-off animation is playing."""
        if base != self.base:
            self.base = base
            if self.until is None:
                self.play(base)

    def tick(self):
        now = time.time()
        if self.until and now > self.until:
            self.play(self.base)
        if self.state == "idle" and now > self.next_trick:
            self.next_trick = now + random.uniform(14, 28)
            self.play(random.choice(["wave", "jump", "dance", "run", "flip", "lift", "coffee", "skate", "guitar",
                                     "hoops", "spin", "shades", "balloon", "snow", "magic"]), 4)

    # drawing
    def body(self, x, y, eyes="open", arms=(0, 0), legs=0, flip=False, look=0, col=BODY, hat=True):
        px = {}
        shade = mix(col, (0, 0, 0), .2)
        for i in range(3, 15):
            for j in range(8):
                px[i, j] = shade if j == 7 else col
        for side, up in enumerate(arms):            # 0 = resting, higher = raised
            for i in ((1, 2) if side == 0 else (15, 16)):
                for j in (4, 5):
                    px[i, j - up] = col
        for k, i in enumerate((4, 6, 11, 13)):
            lift = legs and (k % 2 == legs % 2)
            px[i, 8] = shade
            if not lift:
                px[i, 9] = shade
        for i in (5, 12):
            i += look
            if eyes == "open":
                px[i, 2] = px[i, 3] = EYE
            elif eyes == "shut":
                px[i, 3] = EYE
            elif eyes == "happy":
                px[i, 2] = px[i - 1, 3] = px[i + 1, 3] = EYE
            elif eyes == "sad":
                px[i, 3] = px[i, 4] = EYE
                px[i + (-1 if i < 9 else 1), 2] = EYE
            elif eyes == "wide":
                for a in (0, 1):
                    for b in (1, 2, 3):
                        px[i + a - (i > 9), b] = EYE
                px[i - (i > 9), 1] = (255, 255, 255)
        if hat:
            px.update(self.hat_px())
        for (i, j), c in px.items():
            self.put(x + i, y + (9 - j if flip else j), c)

    def hat_px(self):
        name, p = HATS[self.hat][0], {}

        def row(j, a, b, c):
            for i in range(a, b + 1):
                p[i, j] = c
        if self.state == "Your PC":
            row(-1, 3, 15, (225, 165, 40)), row(-2, 4, 13, YELLOW), row(-3, 6, 11, YELLOW)
        elif name == "party hat":
            row(-1, 6, 11, PINK), row(-2, 7, 10, CYAN), row(-3, 8, 9, PINK), row(-4, 8, 9, YELLOW)
        elif name == "cap":
            row(-1, 4, 17, (50, 100, 190)), row(-2, 4, 13, BLUE), row(-3, 6, 11, BLUE)
        elif name == "top hat":
            row(-1, 3, 14, (75, 72, 90)), row(-2, 5, 12, RED)
            row(-3, 5, 12, (75, 72, 90)), row(-4, 5, 12, (75, 72, 90))
        elif name == "wizard hat":
            row(-1, 2, 15, (90, 70, 180)), row(-2, 5, 12, PURPLE), row(-3, 6, 11, PURPLE)
            row(-4, 7, 10, PURPLE), row(-5, 9, 10, PURPLE)
            p[7, -2] = p[9, -3] = YELLOW
        elif name == "crown":
            row(-1, 5, 12, YELLOW), row(-2, 5, 12, YELLOW)
            for i in (5, 8, 9, 12):
                p[i, -3] = YELLOW
            p[7, -1] = p[10, -1] = RED
        return p

    def put(self, x, y, c):
        if 0 <= x < PW and 0 <= y < PH:
            self.cv[int(y)][int(x)] = c

    def rect(self, x, y, w, h, c):
        for j in range(h):
            for i in range(w):
                self.put(x + i, y + j, c)

    def sprite(self, x, y, art, pal):
        for j, r in enumerate(art):
            for i, ch in enumerate(r):
                if ch in pal:
                    self.put(x + i, y + j, pal[ch])

    def confetti(self, t):
        for i in range(26):
            x = (i * 11 + int(math.sin(t * 3 + i) * 2)) % PW
            self.put(x, int(t * (7 + i % 5) + i * 5) % (PH - 1), flow(i / 9))

    def frame(self):
        self.cv = [[None] * PW for _ in range(PH)]
        t, s = time.time() - self.t0, self.state
        x, y, beat = 6, 13, int(t * 6)
        for i in range(PW):
            self.cv[PH - 1][i] = FAINT
        blink = "shut" if t % 3.4 > 3.25 else "open"
        if s == "idle":
            look = (0, 0, 1, 0, -1, 0)[int(t / 1.7) % 6]
            self.body(x, y, blink, look=look)
        elif s == "typing":
            self.body(x, y, blink, look=1, arms=(0, int(t * 3) % 2))
        elif s in ("hello", "wave"):
            self.body(x, y, "happy" if s == "wave" else blink, arms=(0, 2 + beat % 2 * 2))
        elif s in ("jump", "happy", "levelup"):
            if s != "jump":
                self.confetti(t)
            h = round(abs(math.sin(t * 5)) * 6)
            self.body(x, y - h, "happy", arms=(3, 3) if h > 2 else (0, 0))
        elif s == "party":
            self.confetti(t)
            self.body(x + (beat % 2) * 2 - 1, y, "happy", arms=(beat % 2 * 4, (beat + 1) % 2 * 4), legs=beat)
        elif s == "flip":
            p = t % 1.3 / 1.3
            self.body(x, y - round(math.sin(p * math.pi) * 9), "happy" if p > .75 else "wide", arms=(2, 2), flip=.3 < p < .65)
        elif s == "dance":
            sway = round(math.sin(t * 6) * 3)
            self.body(x + sway, y, "happy", arms=(4, 0) if sway > 0 else (0, 4), legs=beat + 1)
            for i, bx in enumerate((3, 25)):
                n = 9 - int(t * 5 + i * 4) % 9
                self.sprite(bx, n, ["##", "# ", "# "], {"#": flow(t / 3 + i / 2)})
        elif s == "love":
            self.body(x, y, "happy", arms=(1, 1))
            for i in range(3):
                self.sprite(4 + i * 9, 10 - int(t * 6 + i * 4) % 12, ["# #", "###", " # "], {"#": PINK})
        elif s == "eat":
            bite = min(4, int(t * 2))
            self.body(x, y, "happy" if beat % 2 else "open", arms=(0, 1))
            self.sprite(21, 14, [r[bite:].rjust(5) for r in (" ooo ", "oxooo", "ooxoo", " oox ")],
                        {"o": (205, 150, 90), "x": (90, 55, 35)})
            for i in range(3):
                self.put(20 + (beat + i * 2) % 4, 18 + (beat + i) % 4, (205, 150, 90))
        elif s == "lift":
            up = round((math.sin(t * 4) + 1) * 2.5)
            self.body(x, y, "shut" if up > 3 else "wide", arms=(up, up), hat=False)
            self.rect(3, y + 3 - up, 24, 1, (150, 150, 160))
            for bx in (1, 26):
                self.rect(bx, y + 1 - up, 3, 5, (90, 92, 110))
        elif s == "run":
            self.body(x + round(math.sin(t * 2) * 5), y - beat % 2, "wide", arms=(beat % 2, (beat + 1) % 2), legs=beat + 1)
            for i in range(4):
                self.put(PW - int(t * 22 + i * 9) % PW, 15 + i * 2, DIM)
        elif s == "ghost":
            self.body(x, y - 4 + round(math.sin(t * 3) * 2), "wide", arms=(3, 3), col=(205, 210, 235), legs=beat + 1)
        elif s == "coffee":
            sip = t % 3 > 1.8
            self.body(x - 2, y, "shut" if sip else "open", arms=(0, 1 if sip else 0))
            cy = 14 if sip else 17
            self.rect(20, cy, 5, 5, CREAM), self.rect(20, cy, 5, 1, (95, 60, 40)), self.rect(25, cy + 1, 1, 3, CREAM)
            for i in range(3):
                k = (t * 3 + i * 2) % 6
                self.put(21 + i + round(math.sin(t * 3 + i)), cy - 2 - int(k), mix(CREAM, FAINT, k / 6))
        elif s == "skate":
            p = t % 2.4
            h = round(math.sin((p - 1.4) * math.pi) * 7) if p > 1.4 else 0
            self.body(x, y - 3 - h, "happy" if h else "open", arms=(3, 3) if h else (1, 1))
            self.rect(x + 1, y + 7 - h, 16, 1, CYAN), self.put(x, y + 6 - h, CYAN), self.put(x + 17, y + 6 - h, CYAN)
            self.rect(x + 3, y + 8 - h, 2, 2, CREAM), self.rect(x + 13, y + 8 - h, 2, 2, CREAM)
            for i in range(PW):
                self.cv[PH - 1][i] = DIM if (i + int(t * 20)) % 8 < 3 else FAINT
        elif s == "guitar":
            self.body(x + beat % 2, y, "happy", arms=(0, beat % 2))
            gx = x + beat % 2
            self.rect(gx + 3, y + 4, 6, 5, (190, 60, 50)), self.rect(gx + 2, y + 5, 1, 3, (190, 60, 50))
            self.rect(gx + 5, y + 5, 2, 2, EYE)
            for i in range(10):
                self.put(gx + 9 + i, y + 5 - i // 3, (150, 100, 60))
            self.rect(gx + 19, y + 1, 2, 2, CREAM)
            for i in range(3):
                k = int(t * 6 + i * 4) % 12
                self.sprite(2 + i * 11, 11 - k, ["##", "# ", "# "], {"#": (CYAN, PINK, YELLOW)[i]})
        elif s == "magic":
            p = t % 3
            if p < 1.5 or p > 2.4:
                self.body(x, y, "happy" if p > 2.4 else "open", arms=(0, 3 if p > .8 else 1))
                wy = y + (1 if p > .8 else 3)
                self.rect(23, wy - 2, 1, 4, (75, 72, 90)), self.put(23, wy - 3, CREAM)
            for i in range(14):                 # sparkles gather, then burst
                a, d = i * .45 + t * 2, abs(p - 1.95) * 9 + 2
                self.put(x + 9 + round(math.cos(a) * d), y + 3 + round(math.sin(a) * d * .8), (YELLOW, PURPLE, CREAM)[i % 3])
        elif s == "hoops":
            p = t % 1.8 / 1.8
            self.body(0, y, "happy" if p > .8 else "open", look=1, arms=(0, 4 if p < .5 else 1))
            self.rect(28, 2, 2, 8, CREAM), self.rect(29, 10, 1, 13, DIM), self.rect(22, 8, 6, 1, RED)
            for i in range(3):
                self.put(22 + i, 9 + i, CREAM), self.put(27 - i, 9 + i, CREAM)
            q = min(1, p / .6)
            bx = 16 + q * 7
            by = 11 - math.sin(q * math.pi * .8) * 10 if p < .6 else 5 + (p - .6) * 40
            self.rect(int(bx), int(by), 3, 3, (235, 140, 50)), self.put(int(bx) + 1, int(by) + 1, (130, 65, 25))
        elif s == "fish":
            p = t % 4
            self.body(0, y - 2, "wide" if p > 2.8 else blink, look=1, arms=(0, 2 if p > 2.8 else 0))
            for i in range(9):
                self.put(16 + i, y - i // 2 - (2 if p > 2.8 else 0), (150, 100, 60))
            for i in range(PW):
                for j in range(21, PH):
                    self.put(i, j, mix(BLUE, (30, 60, 110), .3 + .3 * math.sin(i * .8 + t * 3 + j)) if i > 17 else (150, 115, 75))
            fy = 20 - round(math.sin((p - 2.8) / 1.2 * math.pi) * 10) if p > 2.8 else 20 + beat % 2
            for j in range(y - 4, fy):
                self.put(25, j, DIM)
            if p > 2.8:
                self.sprite(22, fy, ["# ## ", "#### ", "# ## "], {"#": CYAN}), self.put(25, fy, EYE)
            else:
                self.rect(25, fy, 1, 1, RED)
        elif s == "rocket":
            for i in range(14):
                self.put(i * 13 % PW, int(t * (9 + i % 4 * 5) + i * 7) % PH, CREAM if i % 3 else DIM)
            ry = 5 + round(math.sin(t * 3) * 1.5)
            for i in range(PW):
                self.cv[PH - 1][i] = None
            for i in range(4, 14):
                n = random.randrange(2, 7) - abs(i - 9) // 2
                for j in range(n):
                    self.put(x + i, ry + 13 + j, mix(YELLOW, RED, j / 5))
            self.rect(x + 3, ry + 9, 12, 4, (165, 168, 182)), self.rect(x + 1, ry + 11, 2, 3, RED), self.rect(x + 15, ry + 11, 2, 3, RED)
            self.body(x, ry, "wide", arms=(3, 3))
        elif s == "snow":
            self.body(x, y, "happy", arms=(beat // 2 % 2, 0))
            self.rect(x + 3, y + 5, 12, 1, RED), self.rect(x + 11, y + 6, 2, 3, RED)
            for i in range(24):
                self.put((i * 7 + round(math.sin(t + i) * 2)) % PW, int(t * (3 + i % 3) + i * 5) % (PH - 1), CREAM)
            for i in range(PW):
                self.put(i, PH - 1, CREAM), self.put(i, PH - 2, CREAM) if i % 9 < 4 else None
        elif s == "spin":
            c = math.cos(t * 6)
            self.body(x, y, "happy", arms=(1, 1))
            if c < 0:                            # facing away: no eyes
                self.rect(x + 4, y + 2, 10, 2, BODY)
            src, mid = [row[:] for row in self.cv], x + 8.5
            for j in range(PH - 1):
                for i in range(PW):
                    k = round(mid + (i - mid) / max(.18, abs(c)))
                    self.cv[j][i] = src[j][k] if 0 <= k < PW else None
        elif s == "shades":
            self.body(x, y, "open", arms=(0, 0) if t < 1.4 else (0, 2))
            gy = min(y + 2, int(t * 12) - 2)
            self.rect(x + 3, gy, 12, 1, EYE), self.rect(x + 4, gy + 1, 4, 2, EYE), self.rect(x + 10, gy + 1, 4, 2, EYE)
            if t > 1.4:
                g = int((t - 1.4) * 10) % 14
                if g < 3:
                    self.put(x + 4 + g, gy + 2 - min(g, 1), CREAM), self.put(x + 10 + g, gy + 2 - min(g, 1), CREAM)
        elif s == "rage":
            j = random.choice((-1, 0, 1)) if t > .6 else 0
            self.body(x + j, y, "open", arms=(beat % 2 * 3, (beat + 1) % 2 * 3), col=mix(BODY, (235, 45, 45), t / 1.2), legs=beat + 1)
            for a, b in ((4, 0), (5, 1), (6, 1), (13, 0), (12, 1), (11, 1)):
                self.put(x + j + a, y + b, EYE)
            for i in range(6):
                k = (t * 9 + i * 3) % 9
                self.put(x + 3 - int(k / 2) if i % 2 else x + 14 + int(k / 2), y - 1 - int(k), mix(CREAM, FAINT, k / 9))
        elif s == "balloon":
            h = min(4, round(t * 4)) + round(math.sin(t * 2))
            bx = x + round(math.sin(t * 1.5) * 2)
            self.body(bx, y - h + 1, "wide", arms=(0, 3), legs=beat // 2 + 1, hat=False)
            for j in range(4):
                self.put(bx + 16, y - h - 1 - j, DIM)
            for j, (a, n) in enumerate(((2, 3), (1, 5), (0, 7), (0, 7), (1, 5), (2, 3))):
                self.rect(bx + 13 + a, y - h - 10 + j, n, 1, RED)
            self.rect(bx + 15, y - h - 9, 1, 2, (255, 190, 190))
        elif s == "code":
            fast = time.time() - self.tapped < .35
            self.body(0, y, "open" if t % 3 < 2.8 else "shut", look=1,
                      arms=(int(t * 14) % 2, int(t * 14 + 1) % 2) if fast else (0, 0))
            self.rect(18, 8, 12, 10, (85, 88, 108)), self.rect(19, 9, 10, 8, (24, 26, 36))
            for j in range(4):
                k = j + int(t * (4 if fast else .7))
                self.rect(20 + k % 3, 9 + j * 2, 2 + k * 5 % 5, 1, (ORANGE, GREEN, BLUE, PURPLE)[k % 4])
            self.rect(23, 18, 2, 2, (85, 88, 108)), self.rect(15, 20, 15, 1, (150, 100, 60)), self.rect(28, 21, 1, 2, (150, 100, 60))
            self.rect(16, 19, 5, 1, CREAM if fast else DIM)
        elif s == "wake":
            self.body(x, y - (2 if t < .3 else 0), "wide", arms=(3, 3) if t < .5 else (0, 0))
        elif s == "sleep":
            self.body(x, y + (int(t) % 2 == 0), "shut")
            for i in range(PW):
                self.cv[PH - 1][i] = FAINT
            for i in range(2):
                p = (t / 3 + i / 2) % 1
                self.sprite(20 + int(p * 6), 10 - int(p * 10), ["###", " # ", "###"], {"#": mix(BLUE, FAINT, p)})
        elif s == "sad":
            self.body(x, y, "sad")
            self.sprite(7, 2, ["   #####   ", " ######### ", "###########", " ######### "], {"#": (110, 115, 135)})
            for i in range(6):
                self.put(8 + i * 2, 6 + int(t * 12 + i * 5) % 6, BLUE)
        elif s == "Network":
            self.body(0, y, blink, look=1, arms=(0, beat % 2))
            self.rect(24, 13, 6, 10, (85, 88, 108))
            for j in range(3):
                self.rect(25, 14 + j * 3, 4, 1, (50, 52, 66))
                self.put(25, 14 + j * 3, GREEN if (beat + j) % 3 else YELLOW)
            p = abs(t * 1.3 % 2 - 1)
            self.rect(17 + round(p * 5), 16, 2, 2, CYAN)
            for r in range(3):
                if int(t * 4) % 4 > r:
                    self.put(27, 11 - r * 2, CYAN)
                    self.put(26 - r, 11 - r * 2, CYAN), self.put(28 + r, 11 - r * 2, CYAN)
        elif s == "Websites":
            g = round((math.sin(t * 2) + 1) * 6)
            self.body(x, y, "open", look=1 if g > 6 else -1, arms=(0, 1))
            self.sprite(4 + g, 11, [" ooo ", "o...o", "o...o", "o...o", " ooo ", "    kk", "     kk"],
                        {"o": CREAM, "k": (150, 100, 60), ".": (150, 205, 240)})
            if 3 <= g <= 9:
                self.rect(6 + g, 12, 1, 3, EYE)
        elif s == "Dev":
            self.body(x, y, "open" if beat % 9 else "shut", arms=(beat % 2, (beat + 1) % 2))
            self.rect(x + 4, y + 5, 10, 5, (165, 168, 182))
            self.rect(x + 8, y + 7, 2, 1, CREAM)
            self.rect(x + 2, y + 9, 14, 1, (105, 108, 124))
            for i in range(5):
                k = int(t * 5 + i * 3)
                self.rect(2 + i * 6, 9 - k % 10, 2 + (i + k // 10) % 3, 1, mix(GREEN, FAINT, k % 10 / 10))
        elif s == "Your PC":
            hit = int(t * 4) % 2
            self.body(1, y, "open", look=1, arms=(0, 0 if hit else 3))
            hy = y + 3 if hit else y - 2
            self.rect(18, hy + 1, 3, 1, (150, 100, 60)), self.rect(20, hy - 1, 3, 3, (170, 172, 185))
            self.rect(20, 19, 9, 4, (85, 88, 108)), self.put(27, 21, GREEN)
            if hit:
                for i in range(4):
                    self.put(23 + random.randrange(6), 13 + random.randrange(5), YELLOW)
        elif s == "GitHub":
            self.body(0, y, "open" if beat % 9 else "happy", look=1, arms=(0, 1 + beat % 2))
            self.rect(17, y + 2, 4, 3, CYAN), self.rect(21, y + 2, 2, 1, CYAN)        # a watering can
            for i in range(3):
                self.put(23 + (i * 2 + beat) % 4, y + 3 + int(t * 9 + i * 3) % 5, BLUE)
            for i in range(12):                     # squares that grow greener as he goes
                lv = max(0, min(4, int(t * 2 - i * .5)))
                self.rect(18 + i % 4 * 3, 2 + i // 4 * 3, 2, 2, GREENS[lv])
            for i in range(5):
                h = min(3, int(t * 1.5) - i % 3)
                self.rect(21 + i * 2, PH - 1 - max(0, h), 1, max(0, h), GREENS[3])
        elif s == "Minecraft":
            hit = int(t * 4) % 2
            self.body(0, y, "open", look=1, arms=(0, 0 if hit else 3))
            self.rect(22, 16, 7, 7, (125, 88, 60)), self.rect(22, 16, 7, 2, (100, 180, 80))
            for i, (a, b) in enumerate(((25, 18), (24, 19), (26, 19), (25, 20), (23, 21), (27, 21), (26, 17))):
                if i < t * 2 % 8:
                    self.put(a, b, (55, 38, 28))
            py = y + 1 if hit else y - 4
            self.sprite(17, py, ["  ccc", "    c", "  b c", " b   ", "b    "], {"c": CYAN, "b": (150, 100, 60)})
        else:
            self.body(x, y, "happy")
        return self.cells()

    def cells(self):
        rows = []
        for j in range(0, PH, 2):
            out = ""
            for a, b in zip(self.cv[j], self.cv[j + 1]):
                if a is None and b is None:
                    out += " "
                elif a is None:
                    out += fg(b, "▄")
                elif b is None:
                    out += fg(a, "▀")
                else:
                    out += "\x1b[38;2;%d;%d;%d;48;2;%d;%d;%dm▀\x1b[0m" % (*a, *b)
            rows.append(out)
        return rows


# ───────────────────────────── full-screen UI ─────────────────────────────
KEYS = {"\x1b[A": "up", "\x1b[B": "down", "\x1bOA": "up", "\x1bOB": "down", "\x1b[5~": "pgup", "\x1b[6~": "pgdn",
        "\x1b[C": "right", "\x1b[D": "left", "\x1bOC": "right", "\x1bOD": "left", "\x1b[H": "home", "\x1b[F": "end",
        "\x1b[3~": "del", "\r": "enter", "\n": "enter", "\x7f": "back", "\x08": "back", "\t": "tab",
        "\x1b": "esc", "\x03": "quit", "\x15": "clear", "\x12": "run", "\x04": "demo"}
KEYRE = re.compile(r"\x1b\[200~(.*?)\x1b\[201~|\x1b\[[0-9;?]*[A-Za-z~]|\x1bO.|.", re.S)


def find_tool(name):
    return TOOLS.get(name) or next((t for t in TOOLS.values() if name in t.alias), None)


def join_args(t, args):
    """Let unquoted trailing words belong to the last field."""
    return args[:len(t.args) - 1] + [" ".join(args[len(t.args) - 1:])] if len(args) > len(t.args) > 0 else args


def search(q):
    q = q.strip().lower()
    if " " in q and find_tool(q.split()[0]):
        return [find_tool(q.split()[0])]            # "ping github.com" is a command, not a search
    if not q:
        return list(TOOLS.values())
    scored = []
    for t in TOOLS.values():
        names = (t.name, *t.alias)
        if any(n == q for n in names):
            sc = 0
        elif t.name.startswith(q):
            sc = 1
        elif any(n.startswith(q) for n in names):
            sc = 2
        elif q in t.name or q in t.desc.lower() or q in t.cat.lower():
            sc = 3
        elif re.search(".*".join(map(re.escape, q)), t.name):
            sc = 4
        else:
            continue
        scored.append((sc, len(scored), t))
    return [t for _, _, t in sorted(scored, key=lambda x: x[:2])]


DEMOS = ["""\
# primes, the fast way
def primes(n):
    ok = [True] * n
    for i in range(2, int(n ** 0.5) + 1):
        if ok[i]:
            for j in range(i * i, n, i):
                ok[j] = False
    return [i for i in range(2, n) if ok[i]]

print(primes(120))
""", """\
# draw a fractal
for y in range(-6, 7):
    row = ""
    for x in range(-30, 15):
        z = 0
        for i in range(30):
            z = z * z + complex(x / 15, y / 6)
            if abs(z) > 2:
                break
        row += " .:-=+*#%@"[i // 3]
    print(row)
""", """\
# grow a maze
import random

for _ in range(8):
    print("".join(random.choice("╱╲") for _ in range(44)))
""", """\
# falling triangles
row = 1
for _ in range(10):
    print(f"{row:b}".center(30).replace("0", " ").replace("1", "▲"))
    row ^= row << 1
"""]
TOKEN = re.compile(r"""(?P<c>\#.*)|(?P<s>[rbfRBF]{0,2}(?:"[^"]*"?|'[^']*'?))|(?P<n>\b\d[\w.]*)|(?P<w>[^\W\d]\w*)|(?P<o>.)""", re.S)


def paint_code(line, a, b, cursor=None):
    """Highlight one line of Python, showing columns a to b."""
    import keyword
    out = ""
    for m in TOKEN.finditer(line + (" " if cursor is not None else "")):
        k, w = m.lastgroup, m[0]
        c = {"c": DIM, "s": GREEN, "n": YELLOW}.get(k, CREAM)
        if k == "w":
            c = ORANGE if keyword.iskeyword(w) else CYAN if line[m.end():m.end() + 1] == "(" else CREAM
        for i, ch in enumerate(w, m.start()):
            if a <= i < b:
                ch = ch if ch.isprintable() else "·"
                out += f"\x1b[7m{ch}\x1b[0m" if i == cursor else fg(c, ch)
    return out


class TUI:
    def __init__(self, pet=False):
        self.m = Mascot()
        self.mode = "pet" if pet else "menu"
        self.query, self.sel = "", 0
        self.tool, self.vals, self.field, self.cur = None, [], 0, 0
        self.lines, self.scroll, self.follow, self.note = [], 0, True, ""
        self.proc, self.buf, self.rc = None, b"", None
        self.last, self.term, self.active = {}, None, False
        self.rev, self.cache = 0, (None, [])
        self.code, self.cy, self.cx, self.demo = [""], 0, 0, None
        self.scratch = os.path.join(os.path.dirname(self.m.path), "scratch.py")
        try:
            with open(self.scratch, encoding="utf-8") as f:
                self.code = f.read().split("\n")
        except (OSError, ValueError):
            pass
        self.touched = self.start = time.time()

    # terminal
    def enter(self):
        self.term = WinTerm() if WIN else UnixTerm()
        self.active, self.last = True, {}
        self.write("\x1b[?1049h\x1b[?25l\x1b[?2004h\x1b[?7l\x1b[2J")

    def leave(self):
        if self.active:
            self.active = False
            self.write("\x1b[?7h\x1b[?2004l\x1b[?25h\x1b[?1049l")
            self.term.close()

    def write(self, s):
        self.term.write(s)

    def run(self):
        if not (sys.stdin.isatty() and sys.stdout.isatty()):
            raise Fail("This needs a real terminal.")
        atexit.register(self.leave)
        for sg in filter(None, (signal.SIGTERM, getattr(signal, "SIGHUP", None))):
            signal.signal(sg, lambda *_: sys.exit(0))
        self.enter()
        try:
            while self.step():
                pass
        finally:
            self.stop()
            self.leave()

    def step(self):
        fps = 30 if time.time() - self.start < 1.3 else 5 if self.m.state == "sleep" else 14
        keys = self.term.read(1 / fps)
        if keys is None:
            return False
        for m in KEYRE.finditer(keys):
            if self.key(m) is False:
                return False
        if keys:                                # keep animation speed steady while typing
            time.sleep(.005)
        self.pump()
        quiet = time.time() - self.touched
        self.run_demo()
        self.m.settle("code" if self.mode == "code" else self.anim() if self.proc else "typing" if self.mode == "form" or self.mode == "menu" and self.query and quiet < 4
                      else "sleep" if quiet > 60 else "idle")
        self.m.tick()
        self.draw()
        return True

    # running tools
    def launch(self):
        t = self.tool
        # Arguments travel in the environment, which other users can't read, unlike argv.
        env = {**os.environ, "KIT_ARGS": json.dumps(self.vals), "KIT_CHILD": "1", "COLUMNS": str(self.pane() - 2)}
        cmd = [sys.executable, os.path.realpath(__file__), t.name]
        if t.interactive:
            self.leave()
            print()
            subprocess.run(cmd, env=env)
            try:
                input("\nPress Enter to go back to kit ")
            except (EOFError, KeyboardInterrupt):
                pass
            self.enter()
            self.mode = "menu"
            return
        self.rev += 1
        self.mode, self.lines, self.scroll, self.follow, self.note = "result", [], 0, True, ""
        self.buf, self.rc, self.began = b"", None, time.time()
        self.proc = Runner(cmd, env=env, stdin=subprocess.DEVNULL)
        self.m.play(self.anim())

    def anim(self):
        return self.tool.cat if self.tool.cat in QUIPS else "Dev"

    def pump(self):
        if not self.proc:
            return
        done = self.proc.finished()
        self.buf += self.proc.read(10**9 if done else 32)       # a flood of output mustn't freeze the screen
        *full, self.buf = self.buf.split(b"\n")
        if (done or len(self.buf) > 1_000_000) and self.buf:
            full, self.buf = full + [self.buf], b""
        self.rev += bool(full)
        for x in full:
            x = x[:-1] if x.endswith(b"\r") else x        # Windows line endings
            if self.mode == "code":         # your code may print anything; keep only colours
                x = b"".join(p if i % 2 else clean(p.decode("utf-8", "replace")).encode()
                             for i, p in enumerate(re.split(rb"(\x1b\[[0-9;]*m)", x)))
            if x == b"\f":              # a live tool is starting a new frame
                self.lines, self.follow, self.scroll = [], False, 0
            else:
                self.lines.append(x.decode("utf-8", "replace"))
        del self.lines[:-5000]
        if done:
            self.rc, self.took = self.proc.p.returncode, time.time() - self.began
            self.proc = None
            if self.rc:
                self.m.play("sad", 4)
            elif self.m.gain():
                self.m.play("levelup", 4)
                self.m.quip = f"LEVEL UP! now Lv {self.m.level}"
            else:
                self.m.play("happy", 2.2)

    def stop(self):
        if self.proc:
            self.proc.stop()
            self.proc, self.rc, self.took = None, "stopped", time.time() - self.began
            self.m.play("wave", 1.5)
            self.m.quip = "stopped it"

    def copy(self):
        text = SGR.sub("", "\n".join(self.lines))
        for cmd in (["clip"],) if WIN else (["wl-copy"], ["xclip", "-selection", "clipboard"], ["xsel", "-ib"]):
            if shutil.which(cmd[0]):
                subprocess.run(cmd, input=text.encode("utf-16" if WIN else "utf-8"), creationflags=NO_WINDOW, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                self.note = "copied"
                return
        self.write("\x1b]52;c;" + base64.b64encode(text.encode()).decode() + "\x07")
        self.note = "sent to clipboard"

    # keys
    def key(self, m):
        raw = m[0]
        k = KEYS.get(raw)
        text = m[1] if m[1] is not None else raw if raw.isprintable() else ""
        slept, self.touched = self.m.state == "sleep", time.time()
        if slept:
            self.m.play("wake", 1)
        if k == "quit":
            return False
        if time.time() - self.start < .9:
            self.start = 0          # any key skips the intro
        return getattr(self, "key_" + self.mode)(k, text)

    def key_menu(self, k, text):
        hits = search(self.query)
        if k == "esc":
            if not self.query:
                return False
            self.query, self.sel = "", 0
        elif k in ("up", "down"):
            self.sel = (self.sel + (1 if k == "down" else -1)) % max(1, len(hits))
        elif k in ("pgup", "pgdn"):
            self.sel = max(0, min(len(hits) - 1, self.sel + (8 if k == "pgdn" else -8)))
        elif k == "tab":
            self.m.play(random.choice(list(TRICKS.values())), 3)
        elif k == "back":
            self.query, self.sel = self.query[:-1], 0
        elif k == "clear":
            self.query, self.sel = "", 0
        elif k == "enter" and hits:
            t = hits[min(self.sel, len(hits) - 1)]
            word, _, rest = self.query.strip().partition(" ")
            self.open(t, rest.strip() if find_tool(word.lower()) is t else "")
        elif text:
            self.query, self.sel = (self.query + " ".join(text.split("\n")))[:4000], 0

    def open(self, t, given=""):
        if t.name == "pet":
            self.mode = "pet"
            self.m.play("love", 2)
            return
        self.tool, self.vals, self.field = t, [d or "" for _, d in t.args], 0
        if given and t.args:
            try:
                args = join_args(t, shlex.split(given)) if len(t.args) > 1 else [given]
            except ValueError:
                args = [given]
            self.vals[:len(args)] = args
            if all(v.strip() or d is not None for v, (_, d) in zip(self.vals, t.args)):
                self.launch()
                return
        if t.args:
            self.mode, self.cur, self.note = "form", len(self.vals[0]), ""
        else:
            self.launch()

    def key_form(self, k, text):
        v = self.vals[self.field]
        if k == "esc":
            self.mode = "menu"
        elif k == "enter":
            if not v.strip():
                d = self.tool.args[self.field][1]
                if d is None:
                    self.note = "this one's required"
                    return
                self.vals[self.field] = d
            self.note = ""
            if self.field + 1 < len(self.vals):
                self.move(1)
            else:
                self.launch()
        elif k in ("tab", "down", "up"):
            self.move(-1 if k == "up" else 1)
        elif k in ("left", "right"):
            self.cur = max(0, min(len(v), self.cur + (1 if k == "right" else -1)))
        elif k in ("home", "end"):
            self.cur = 0 if k == "home" else len(v)
        elif k == "back" and self.cur:
            self.vals[self.field], self.cur = v[:self.cur - 1] + v[self.cur:], self.cur - 1
        elif k == "del":
            self.vals[self.field] = v[:self.cur] + v[self.cur + 1:]
        elif k == "clear":
            self.vals[self.field], self.cur = "", 0
        elif text and not k:
            text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\0", "")
            if len(json.dumps(self.vals)) + len(json.dumps(text)) > (30_000 if WIN else 120_000):      # the most one env variable holds
                self.note = "too long to paste; save it and use @file"
                return
            self.vals[self.field], self.cur = v[:self.cur] + text + v[self.cur:], self.cur + len(text)

    def move(self, d):
        self.field = (self.field + d) % len(self.vals)
        self.cur = len(self.vals[self.field])

    def key_result(self, k, text):
        page = max(1, self.room - 2)
        jump = {"up": -1, "down": 1, "pgup": -page, "pgdn": page, "home": -10**9, "end": 10**9}.get(k)
        if jump:
            self.scroll = max(0, min(self.maxscroll, self.scroll + jump))
            self.follow = self.scroll >= self.maxscroll
        elif k == "esc":
            if self.proc:
                self.stop()
            else:
                self.mode = "menu"
        elif self.proc:
            return
        elif k in ("back", "enter"):
            self.mode = "menu"
        elif text == "r":
            self.launch()
        elif text == "e" and self.tool.args:
            self.mode, self.field, self.cur = "form", 0, len(self.vals[0])
        elif text == "c":
            self.copy()
        elif text == "s":
            d = os.path.expanduser("~/Documents/kit")
            path = os.path.join(d, f"{self.tool.name}-{dt.datetime.now():%Y-%m-%d-%I%M%S%p}.txt")
            try:
                os.makedirs(d, exist_ok=True)
                with open(path, "x", encoding="utf-8") as f:
                    f.write(SGR.sub("", "\n".join(self.lines)) + "\n")
                self.note = "saved to ~/Documents/kit"
            except OSError as e:
                self.note = f"couldn't save: {e.strerror}"
        elif text == "q":
            return False

    def key_pet(self, k, text):
        if k == "esc" or text == "q":
            self.mode = "menu"
        elif text == "h":
            self.m.next_hat()
        elif text == "x":
            self.mode, self.lines, self.rc, self.note = "code", [], None, ""
            self.cy, self.cx = len(self.code) - 1, len(self.code[-1])
        elif text in TRICKS and text:
            self.m.play(TRICKS[text], 4)

    # coding mode
    def save_code(self):
        try:
            os.makedirs(os.path.dirname(self.scratch), exist_ok=True)
            with open(self.scratch, "w", encoding="utf-8") as f:
                f.write("\n".join(self.code))
        except OSError as e:
            self.note = f"couldn't save: {e.strerror}"

    def run_code(self, src):
        self.lines, self.buf, self.rc, self.began = [], b"", None, time.time()
        env = {k: v for k, v in os.environ.items() if not k.startswith("KIT_")}
        with tempfile.TemporaryFile() as f:
            f.write(src.encode())
            f.seek(0)
            # -P keeps files in your home folder from shadowing Python's own modules.
            self.proc = Runner([sys.executable, "-u", *(["-P"] if sys.version_info >= (3, 11) else []), "-"], stdin=f,
                               cwd=os.path.expanduser("~"),
                               env={**env, "PYTHONIOENCODING": "utf-8", "COLUMNS": str(self.pane())})

    def run_demo(self):
        """He writes a program himself, runs it for real, then starts another."""
        if self.mode != "code" or not self.demo or self.proc:
            return
        d, now = self.demo, time.time()
        if d["ran"]:
            if now - self.began > 6:
                self.start_demo((d["n"] + 1) % len(DEMOS))
            return
        d["at"] = min(len(DEMOS[d["n"]]), int((now - d["t"]) * 32))
        self.m.tapped = self.touched = now
        if d["at"] == len(DEMOS[d["n"]]):
            d["ran"] = True
            self.run_code(DEMOS[d["n"]])

    def start_demo(self, n):
        self.demo, self.lines, self.rc = {"n": n, "t": time.time(), "at": 0, "ran": False}, [], None

    def key_code(self, k, text):
        if k == "esc":
            if self.proc:
                self.stop()
            elif self.demo:
                self.lines, self.rc = [], None
            else:
                self.save_code()
                self.mode = "pet"
            self.demo = None
            return
        if self.proc:
            return
        if k == "demo":
            self.start_demo(random.randrange(len(DEMOS)))
            return
        if self.demo:                       # any other key hands the keyboard back
            self.demo, self.lines, self.rc = None, [], None
            return
        if k == "run":
            self.save_code()
            self.run_code("\n".join(self.code))
            return
        line, x = self.code[self.cy], self.cx
        self.m.tapped = time.time()
        if k in ("up", "down", "pgup", "pgdn"):
            self.cy = max(0, min(len(self.code) - 1, self.cy + {"up": -1, "down": 1, "pgup": -10, "pgdn": 10}[k]))
            self.cx = min(x, len(self.code[self.cy]))
        elif k == "left":
            if x:
                self.cx -= 1
            elif self.cy:
                self.cy -= 1
                self.cx = len(self.code[self.cy])
        elif k == "right":
            if x < len(line):
                self.cx += 1
            elif self.cy + 1 < len(self.code):
                self.cy, self.cx = self.cy + 1, 0
        elif k in ("home", "end"):
            self.cx = 0 if k == "home" else len(line)
        elif k == "enter":
            ind = len(line) - len(line.lstrip(" "))
            ind = min(ind, x) + (4 if line[:x].rstrip().endswith(":") else 0)
            self.code[self.cy:self.cy + 1] = [line[:x], " " * ind + line[x:]]
            self.cy, self.cx = self.cy + 1, ind
        elif k == "back":
            if x:
                n = 4 if not line[:x].strip() and x % 4 == 0 else 1
                self.code[self.cy], self.cx = line[:x - n] + line[x:], x - n
            elif self.cy:
                self.cx = len(self.code[self.cy - 1])
                self.code[self.cy - 1:self.cy + 1] = [self.code[self.cy - 1] + line]
                self.cy -= 1
        elif k == "del":
            if x < len(line):
                self.code[self.cy] = line[:x] + line[x + 1:]
            elif self.cy + 1 < len(self.code):
                self.code[self.cy:self.cy + 2] = [line + self.code[self.cy + 1]]
        elif k == "clear":
            self.code[self.cy], self.cx = "", 0
        elif k == "tab" or text and not k:
            text = "    " if k == "tab" else text.replace("\r\n", "\n").replace("\r", "\n").replace("\t", "    ")
            new = (line[:x] + text).split("\n")
            self.cx = len(new[-1])
            new[-1] += line[x:]
            self.code[self.cy:self.cy + 1] = new
            self.cy += len(new) - 1

    def view_code(self, w, h):
        if self.demo:
            code = DEMOS[self.demo["n"]][:self.demo["at"]].split("\n")
            cy, cx, who = len(code) - 1, len(code[-1]), "he's driving"
        else:
            code, cy, cx, who = self.code, self.cy, self.cx, "scratch.py"
        eh = max(3, (h - 3) * 3 // 5)
        top, room = max(0, min(cy - eh // 2, len(code) - eh)), w - 6
        a = max(0, cx - room + 1)
        out = [fg(ORANGE, "CODING MODE", True) + fg(DIM, f"  {who}")]
        for i in range(top, top + eh):
            if i >= len(code):
                out.append("")
            else:
                on = i == cy
                out.append(fg(ORANGE if on else FAINT, str(i + 1).rjust(3)) + "  "
                           + paint_code(code[i], a if on else 0, (a if on else 0) + room, cx if on else None))
        st = (fg(ORANGE, "running, esc to stop") if self.proc else fg(YELLOW, "stopped") if self.rc == "stopped" else
              fg(DIM, "output") if self.rc is None else fg(RED, "✗ crashed") if self.rc else fg(GREEN, "✓ worked"))
        out += [fg(FAINT, "── ") + st + " " + fg(FAINT, "─" * max(0, w - 4 - vis(st)))]
        oh = max(1, h - len(out))
        return out + [x for line in self.lines[-oh:] for x in wrap(line[:4000], w)][-oh:]

    # drawing
    def layout(self):
        try:
            c, r = os.get_terminal_size(1)
        except OSError:
            c, r = 80, 24
        c, r = max(c, 20), max(r, 6)
        return c, r, r >= 27 and c >= 50, c >= 78 and r >= 17

    def pane(self):
        c, _, _, side = self.layout()
        return max(20, c - (PW + 7 if side else 4))

    def draw(self):
        cols, rows, big, side = self.layout()
        now = time.time() - self.start
        out = []
        if big:
            pad = " " * ((cols - 44) // 2)
            out += [""] + [pad + r for r in banner(time.time() - 1.7e9, min(1, now / 1.1))]
            tag = f"{len(TOOLS)} tools  ·  Lv {self.m.level}  ·  {stamp(dt.datetime.now(), '%-I:%M %p')}"
            out.append(" " * max(0, (cols - len(tag)) // 2) + fg(DIM, tag))
        h = rows - len(out) - 3
        self.room = h
        w = self.pane()
        body = getattr(self, "view_" + self.mode)(w, h)
        line_c = (122, 72, 56)
        edge = fg(line_c, "│")
        title = "" if big else "─ AGENT "
        rule = lambda a, s, b: fg(line_c, a + s + "─" * (cols - 2 - len(s)) + b)
        out.append(rule("╭", title, "╮"))
        left = self.view_left(h) if side else None
        for i in range(h):
            line = fit(body[i] if i < len(body) else "", w)
            if side:
                line = fit(left[i], PW) + " " + fg(FAINT, "│") + " " + line
            out.append(edge + " " + line + " " + edge)
        out.append(rule("╰", "", "╯"))
        hints = {"menu": "type to search   ↑↓ pick   enter open   tab trick   esc quit",
                 "form": "enter next/run   tab switch field   ctrl+u clear   esc back",
                 "result": "esc stop" if self.proc else "esc back   r rerun   e edit   c copy   s save   ↑↓ scroll",
                 "code": "ctrl+r run   ctrl+d let him code   esc " + ("stop" if self.proc or self.demo else "back"),
                 "pet": "press a letter   x coding mode   h hat   esc back"}[self.mode]
        out.append("  " + (fg(YELLOW, self.note) + "   " if self.note else "") + fg(DIM, hints))
        buf = ""
        for i, line in enumerate(out[:rows]):
            line = fit(line, cols)
            if self.last.get(i) != (cols, line):
                self.last[i] = (cols, line)
                buf += f"\x1b[{i + 1};1H{line}"
        if buf:
            self.write("\x1b[?2026h" + buf + "\x1b[?2026l")

    def view_left(self, h):
        art = self.m.frame()
        q = self.m.quip
        for line in reversed(wrap(q, PW - 4)[:2]):
            art.append(fg(CREAM, line.strip().center(PW)))
        if h >= 16:
            lo, hi = 3 * (self.m.level - 1) ** 2, 3 * self.m.level ** 2
            art.append("")
            art.append(f"  {fg(ORANGE, f'Lv {self.m.level}', True)} {bar((self.m.xp - lo) / (hi - lo), 13, ORANGE)} {fg(DIM, f'{self.m.xp} xp')}")
        gap = max(0, (h - len(art)) // 2)
        return ([""] * gap + art + [""] * h)[:h]

    def view_menu(self, w, h):
        hits = search(self.query)
        self.sel = min(self.sel, max(0, len(hits) - 1))
        cur = fg(ORANGE, "█") if int(time.time() * 2) % 2 else " "
        top = [fg(ORANGE, "❯ ", True) + (fg(CREAM, self.query[-(w - 4):]) + cur if self.query else cur + fg(DIM, "search, or type a command like: ping github.com")), ""]
        rows, at, cat = [], 0, None
        for i, t in enumerate(hits):
            c = CATS[t.cat]
            if not self.query and t.cat != cat:
                cat = t.cat
                if rows:
                    rows.append("")
                rows.append(fg(c, t.cat.upper(), True))
            if i == self.sel:
                at = len(rows)
                rows.append(fg(c, "▌", True) + bg(mix(c, (18, 16, 24), .78), "")[:-4] + fg(CREAM, " " + t.name.ljust(11), True)[:-4]
                            + f"\x1b[22;38;2;{CREAM[0]};{CREAM[1]};{CREAM[2]}m" + t.desc.ljust(max(0, w - 14)) + "\x1b[0m")
            else:
                rows.append("  " + fg(CREAM, t.name.ljust(11)) + fg(DIM, t.desc))
        if not hits:
            rows = [fg(DIM, "Nothing matches that.")]
        room = max(1, h - 2)
        off = max(0, min(len(rows) - room, at - room // 2))
        return top + rows[off:off + room]

    def view_form(self, w, h):
        t = self.tool
        out = [fg(CATS[t.cat], t.name, True) + "  " + fg(DIM, t.desc), ""]
        for i, ((label, _), v) in enumerate(zip(t.args, self.vals)):
            on = i == self.field
            out.append(fg(CREAM if on else DIM, label))
            show = "".join("⏎" if c == "\n" else c if c.isprintable() else "·" for c in v)
            room = w - 5
            if on:
                a = max(0, self.cur - room + 1)
                show += " "
                x = self.cur
                body = fg(CREAM, show[a:x]) + f"\x1b[7m{show[x]}\x1b[0m" + fg(CREAM, show[x + 1:a + room])
            else:
                body = fg(DIM, show[:room])
            out += [fg(ORANGE if on else FAINT, "❯ ") + body, ""]
        return out

    def view_result(self, w, h):
        t = self.tool
        if self.proc:
            st = fg(ORANGE, "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"[int(time.time() * 10) % 10] + f" running {time.time() - self.began:.0f}s")
        elif self.rc == "stopped":
            st = fg(YELLOW, "■ stopped")
        else:
            st = fg(RED, "✗ failed") if self.rc else fg(GREEN, f"✓ done in {self.took:.1f}s")
        if self.cache[0] != (self.rev, w):
            self.cache = (self.rev, w), [x for line in self.lines for x in wrap(line, w)]
        rows = self.cache[1]
        room = max(1, h - 2)
        self.maxscroll = max(0, len(rows) - room)
        self.scroll = self.maxscroll if self.follow and self.proc else min(self.scroll, self.maxscroll)
        more = fg(DIM, f"  {self.scroll + 1}-{min(len(rows), self.scroll + room)} of {len(rows)}") if self.maxscroll else ""
        return [fg(CATS[t.cat], t.name, True) + "  " + st + more, ""] + rows[self.scroll:self.scroll + room]

    def view_pet(self, w, h):
        out = [fg(PINK, "PLAYGROUND", True), "", f"  {fg(ORANGE, 'x', True)}  {fg(CREAM, 'coding mode', True)}"
               + f"     {fg(ORANGE, 'h', True)}  {fg(CREAM, 'change hat', True)}", ""]
        cells = [f"  {fg(ORANGE, k, True)}  " + fg(CREAM if self.m.state == s else DIM, TRICK_NAMES.get(s, s).ljust(13), self.m.state == s)
                 for k, s in TRICKS.items()]
        half = (len(cells) + 1) // 2
        out += [a + (cells[i + half] if i + half < len(cells) else "") for i, a in enumerate(cells[:half])]
        out += ["", fg(DIM, "Hats unlock as you use tools:")]
        out += ["  " + (fg(GREEN, "✓ ") if lv <= self.m.level else fg(FAINT, "· "))
                + fg(CREAM if lv <= self.m.level else DIM, f"{n}  Lv {lv}") for n, lv in HATS[1:]]
        return out


# ───────────────────────────── command line ─────────────────────────────
def usage():
    say()
    if COLOR and columns() >= 48:
        for r in banner(1.1):
            say("  " + r)
    else:
        say("  AGENT")
    say("\n  " + fg(CREAM, "kit", True) + fg(DIM, " opens the menu, or run a tool directly:"))
    cat = None
    for t in TOOLS.values():
        if t.cat != cat:
            cat = t.cat
            say("\n  " + fg(CATS[cat], cat, True))
        a = " ".join(f"<{l}>" if d is None else f"[{l}]" for l, d in t.args)
        say(f"    {fg(CREAM, t.name.ljust(11))}{fg(DIM, t.desc + ('   ' + a if a else ''))}")
    say()


def load_plugins():
    """Every .py in ~/.config/kit (%APPDATA%\\kit on Windows) can use @tool, say, head, kv, Fail and the rest of this file."""
    d = folder_for("config")
    for f in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        if f.endswith(".py"):
            try:
                with open(os.path.join(d, f), encoding="utf-8") as fh:
                    exec(compile(fh.read(), os.path.join(d, f), "exec"), {**globals(), "__name__": "kit_plugin"})
            except Exception as e:
                print(f"kit: skipped plugin {f}: {e}", file=sys.stderr)
    for t in TOOLS.values():
        CATS.setdefault(t.cat, ORANGE)
    order = list(CATS)
    for name, t in sorted(TOOLS.items(), key=lambda x: order.index(x[1].cat)):
        TOOLS[name] = TOOLS.pop(name)


def main():
    global COLOR
    for f in (sys.stdin, sys.stdout, sys.stderr):
        if f is not None and hasattr(f, "reconfigure"):
            f.reconfigure(encoding="utf-8", errors="replace")
    if WIN and COLOR and not CHILD and not console_mode(-11, on=0x5):
        COLOR = False                           # a console from before Windows 10 colours
    argv = sys.argv[1:]
    load_plugins()
    try:
        if not argv and sys.stdin.isatty() and sys.stdout.isatty():
            TUI().run()
            return 0
        if not argv or argv[0] in ("help", "-h", "--help"):
            usage()
            return 0
        name = argv[0].lower()
        t = find_tool(name)
        if not t:
            near = difflib.get_close_matches(name, TOOLS, 1)
            raise Fail(f"No tool called {clean(name)}." + (f" Did you mean {near[0]}?" if near else " Try: kit help"))
        if CHILD and "KIT_ARGS" in os.environ:
            args = json.loads(os.environ.pop("KIT_ARGS"))
        else:
            args = argv[1:]
            args = join_args(t, args)
            if len(args) > len(t.args):
                raise Fail(f"{t.name} doesn't take any options.")
            for label, default in t.args[len(args):]:
                if default is not None:
                    args.append(default)
                elif not sys.stdin.isatty():
                    args.append(sys.stdin.read().rstrip("\n"))
                else:
                    args.append(input(fg(ORANGE, f"{label}: ")))
                if default is None and not args[-1].strip():
                    raise Fail(f"{t.name} needs: {label}")
        t.fn(*args)
        return 0
    except KeyboardInterrupt:
        say()
        return 130
    except BrokenPipeError:
        os.dup2(os.open(os.devnull, os.O_WRONLY), 1)
        return 0
    except Fail as e:
        msg = str(e)
    except EOFError:
        msg = "No input given."
    except (TimeoutError, socket.timeout):
        msg = "Timed out. It may be offline or blocking us."
    except socket.gaierror:
        msg = "Couldn't find that address. Check the spelling and your connection."
    except urllib.error.URLError as e:
        msg = f"Couldn't connect: {clean(getattr(e.reason, 'strerror', None) or e.reason)}"
    except (OSError, http.client.HTTPException, ValueError) as e:
        msg = clean(getattr(e, "strerror", None) or e or type(e).__name__)
    print(fg(RED, "✗ " + msg), file=sys.stdout if CHILD else sys.stderr, flush=True)
    return 1


if __name__ == "__main__":
    sys.exit(main())
