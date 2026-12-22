"""Runs the real tools on this machine. Nothing here needs the internet."""
import os, re, socket, subprocess, sys, tempfile, time, unittest

KIT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "kit.py")
WIN = os.name == "nt"


def kit(*args, stdin="", ok=True):
    r = subprocess.run([sys.executable, KIT, *args], input=stdin, capture_output=True, encoding="utf-8", timeout=120)
    out = r.stdout + r.stderr
    assert "Traceback" not in out and (r.returncode == 0) == ok, f"kit {args} -> {r.returncode}\n{out}"
    return out


class Tools(unittest.TestCase):
    def test_text_tools(self):
        self.assertIn('"a": 1', kit("json", '{"a":1}'))
        self.assertIn('"é漢": "✓"', kit("json", stdin='{"é漢":"✓"}'))
        self.assertIn("aGk=", kit("b64", "hi"))
        self.assertIn("900150983cd24fb0d6963f7d28e17f72", kit("hash", "abc"))
        self.assertIn("Fri Dec 25 2026, 12:00:00 AM", kit("time", "2026-12-25T00:00:00Z"))
        self.assertRegex(kit("time"), r"\d:\d\d:\d\d [AP]M")
        self.assertIn("matches       2", kit("regex", r"\d", "a1b2"))
        self.assertIn("rgb(217, 119, 87)", kit("color", "#d97757"))
        self.assertIn("needs", kit("json", ok=False))

    def test_sys(self):
        out = kit("sys")
        print(re.search("system.*", out)[0])
        self.assertRegex(out, r"RAM .*\d%")
        self.assertRegex(out, r"python\S*\s+\d", "this Python should be among the apps or nothing is readable") if WIN else None

    def test_dash_shows_processes(self):
        self.assertRegex(kit("dash"), r"\n  \d+ +\S+.*%.*B")

    def test_health(self):
        self.assertIn("Failed services", kit("health"))

    def test_ping(self):
        self.assertIn("lost          0 of 2", kit("ping", "127.0.0.1", "2")) if WIN or os.path.exists("/bin/ping") or os.path.exists("/usr/bin/ping") else None

    def test_ports(self):
        code = "import socket,time;s=socket.create_server(('127.0.0.1',0));print(s.getsockname()[1],flush=True);time.sleep(90)"
        p = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
        try:
            port = p.stdout.readline().strip()
            self.assertRegex(kit("port", port), rf"{port} +python\S* +pid {p.pid}\b" if not WIN else rf"{port} +python")
            self.assertIn("●", kit("scan", "127.0.0.1", port))
            self.assertIn("Left it alone", kit("killport", port, stdin="n\n"))
            self.assertIsNone(p.poll())
            self.assertIn("is free", kit("killport", port, stdin="y\n"))
            p.wait(5)
            self.assertIn("Nothing. It's free", kit("port", port))
        finally:
            p.kill()
            p.wait()
            p.stdout.close()

    def test_files(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "sub", "deep"))
            with open(os.path.join(d, "sub", "deep", "é.txt"), "w", encoding="utf-8") as f:
                f.write("one\nNEEDLE here\n" + "x" * 300_000)
            with open(os.path.join(d, "bin"), "wb") as f:
                f.write(b"\0needle")
            out = kit("find", "needle", d)
            self.assertIn("é.txt", out)
            self.assertIn("1 matches", out)
            self.assertRegex(kit("big", d), r"29\d\.\d KB.*sub/|30\d\.\d KB.*sub/")

    def test_junk_and_ip(self):
        self.assertIn("Nothing was deleted", kit("junk"))
        kit("ip")

    def test_serve(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "a.txt"), "w") as f:
                f.write("shared!")
            with socket.create_server(("127.0.0.1", 0)) as s:
                port = s.getsockname()[1]
            p = subprocess.Popen([sys.executable, "-X", "utf8", KIT, "serve", d, str(port)], stdout=subprocess.PIPE, encoding="utf-8")
            try:
                key = next(m[1] for m in (re.search(r"http://\S+:\d+/(\S+)/", x) for x in p.stdout) if m)
                time.sleep(.5)

                def get(path):
                    with socket.create_connection(("127.0.0.1", port), 5) as s:
                        s.sendall(f"GET {path} HTTP/1.0\r\n\r\n".encode())
                        return b"".join(iter(lambda: s.recv(4096), b""))
                self.assertIn(b"shared!", get(f"/{key}/a.txt"))
                self.assertIn(b"404", get("/a.txt"))
                self.assertNotIn(b" 200 ", get(f"/{key}/..%2f..%2f..%5c..%5cWindows/win.ini"))
            finally:
                p.kill()
                p.wait()
                p.stdout.close()

    def test_plugin(self):
        with tempfile.TemporaryDirectory() as d:
            os.mkdir(os.path.join(d, "kit"))
            with open(os.path.join(d, "kit", "x.py"), "w", encoding="utf-8") as f:
                f.write('@tool("hey", "Mine", "é", ("n", "you"))\ndef hey(n):\n    head("yo " + n)\n')
            os.environ["XDG_CONFIG_HOME"] = d
            try:
                self.assertIn("yo you", kit("hey"))
            finally:
                del os.environ["XDG_CONFIG_HOME"]


if __name__ == "__main__":
    unittest.main()
