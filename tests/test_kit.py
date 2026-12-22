"""Run: python3 -m unittest discover tests"""
import io, os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import kit


class Tests(unittest.TestCase):
    def test_clean_strips_terminal_codes(self):
        self.assertEqual(kit.clean("a\x1b]52;c;x\x07b\x9bc\u202e"), "a]52;c;xbc")

    def test_wrap_and_fit_respect_width(self):
        s = "\x1b[31m" + "ab漢字cd" * 5 + "\x1b[0m"
        self.assertTrue(all(kit.vis(x) <= 7 for x in kit.wrap(s, 7)))
        self.assertEqual("".join(kit.SGR.sub("", x) for x in kit.wrap(s, 7)), "ab漢字cd" * 5)
        self.assertEqual(kit.vis(kit.fit("hi", 9)), 9)

    def test_host(self):
        self.assertEqual(kit.host_of("https://GitHub.com:443/x"), "github.com")
        self.assertEqual(kit.host_of("::1"), "::1")
        for bad in ("-f", "", "a b", "x;id"):
            with self.assertRaises(kit.Fail):
                kit.host_of(bad)

    def test_url_scheme(self):
        self.assertEqual(kit.url_of("a.com"), "https://a.com")
        with self.assertRaises(kit.Fail):
            kit.url_of("file:///etc/passwd")

    def test_varint(self):
        for n in (0, 127, 128, 25565, 2**31 - 1):
            self.assertEqual(kit.read_varint(io.BytesIO(kit.varint(n))), n)

    def test_search(self):
        self.assertEqual(kit.search("whois")[0].name, "domain")
        self.assertEqual(kit.search("js")[0].name, "json")
        self.assertEqual(kit.search("qqqq"), [])

    def test_command_in_search_bar(self):
        self.assertEqual([t.name for t in kit.search("ping github.com")], ["ping"])
        t = kit.TOOLS["regex"]
        self.assertEqual(kit.join_args(t, ["a", "b", "c"]), ["a", "b c"])

    def test_dns_reply(self):
        q = b"\x01a\x02bc\0"
        head = b"\0\0\x81\x80\0\x01\0\x03\0\0\0\0" + q + b"\0\x01\0\x01"
        rr = lambda kind, d: b"\xc0\x0c" + kit.struct.pack(">HHIH", kind, 1, 60, len(d)) + d
        reply = head + rr(1, bytes([1, 2, 3, 4])) + rr(15, b"\0\x05\xc0\x0c") + rr(16, b"\x02hi\x01!")
        self.assertEqual(kit.dns_parse(reply), ["1.2.3.4", "5 a.bc.", '"hi" "!"'])
        loop = b"\0" * 12 + b"\xc0\x0c"
        with self.assertRaises(ValueError):
            kit.dns_name(loop, 12)

    def test_every_animation_draws(self):
        m = kit.Mascot()
        m.save = lambda: None
        for hat in range(len(kit.HATS)):
            m.hat = hat
            for state in kit.QUIPS:
                m.play(state)
                for back in (0, .4, 1.1, 3.3, 9.7):
                    m.t0 = kit.time.time() - back
                    self.assertEqual({kit.vis(r) for r in m.frame()}, {kit.PW}, state)


if __name__ == "__main__":
    unittest.main()
