"""Opens the full-screen menu in a pretend terminal and presses real keys.
Needs pyte, plus pywinpty on Windows; skipped without them."""
import os, sys, tempfile, threading, time, unittest

try:
    import pyte
    if os.name == "nt":
        import winpty
except ImportError:
    pyte = None
KIT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "kit.py")
UP, DOWN, LEFT = "\x1b[A", "\x1b[B", "\x1b[D"


class Term:
    def __init__(self, home, rows=36, cols=110):
        env = {**os.environ, "XDG_DATA_HOME": home, "XDG_CONFIG_HOME": home, "TERM": "xterm-256color"}
        self.screen = pyte.Screen(cols, rows)
        self.stream = pyte.ByteStream(self.screen)
        self.lock, self.code = threading.Lock(), None
        if os.name == "nt":
            self.p = winpty.PtyProcess.spawn([sys.executable, KIT], dimensions=(rows, cols), env=env)
        else:
            import fcntl, pty, struct, termios
            self.pid, self.fd = pty.fork()
            if self.pid == 0:
                time.sleep(.3)
                os.execvpe(sys.executable, [sys.executable, KIT], env)
            fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
        threading.Thread(target=self.pull, daemon=True).start()

    def pull(self):
        while True:
            try:
                b = self.p.read(65536).encode() if os.name == "nt" else os.read(self.fd, 65536)
            except (OSError, EOFError):
                return
            with self.lock:
                self.stream.feed(b)

    def text(self):
        with self.lock:
            return "\n".join(self.screen.display)

    def press(self, keys, gap=.02):
        for k in [keys] if keys.startswith("\x1b") else keys:
            self.p.write(k) if os.name == "nt" else os.write(self.fd, k.encode())
            time.sleep(gap)

    def see(self, what, secs=20):
        end = time.time() + secs
        while time.time() < end:
            if what in self.text():
                return
            time.sleep(.05)
        raise AssertionError(f"never saw {what!r}. Screen:\n{self.text()}")

    def exit_code(self, secs=10):
        end = time.time() + secs
        while time.time() < end:
            if os.name == "nt":
                if not self.p.isalive():
                    return self.p.exitstatus
            else:
                pid, st = os.waitpid(self.pid, os.WNOHANG)
                if pid:
                    return os.WEXITSTATUS(st) if os.WIFEXITED(st) else -os.WTERMSIG(st)
            time.sleep(.05)
        raise AssertionError("didn't quit")


@unittest.skipUnless(pyte, "pyte isn't installed")
class Screen(unittest.TestCase):
    def test_everything(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) if sys.version_info >= (3, 10) else tempfile.TemporaryDirectory() as home:
            t = Term(home)
            t.see("type a command like")
            t.see("▀")                                      # the mascot
            t.press("uuid 2\r")                             # a whole command in the search bar
            t.see("done in")
            t.press("\x1b")
            t.see("❯ uuid 2")
            t.press("\x15json\r")
            t.see("JSON, or @file")
            t.press('{"abd":1}')
            for _ in range(5):
                t.press(LEFT)
            t.press("c")                                    # arrows: lands inside the word
            t.see('{"abcd":1}')
            t.press("\r")
            t.see('"abcd": 1')
            t.see("done in")                                # until then, esc means stop
            t.press("\x1b")
            t.press("\x15pet\r")
            t.see("PLAYGROUND")
            t.press("s")
            t.see("do a kickflip")
            t.press("x")
            t.see("CODING MODE")
            t.press("for i in range(3):\rprint(i*7, 'é✓')\x12")
            t.see("14 é✓")
            t.see("worked")
            t.press("\x15    while 1: print('spam')\x12")
            t.see("running, esc to stop")
            time.sleep(1)
            t.press("\x1b")
            t.see("stopped")
            t.press("\x1b")
            t.see("PLAYGROUND")
            t.press("\x03")
            self.assertEqual(t.exit_code(), 0)
            with open(os.path.join(home, "kit", "scratch.py"), encoding="utf-8") as f:
                self.assertIn("for i in range(3):\n    ", f.read())


if __name__ == "__main__":
    unittest.main()
