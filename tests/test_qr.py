"""QR encoder checks. The golden fingerprints were verified by decoding the codes
with an independent reader (zxing-cpp) when they were recorded."""

import hashlib
import re
import unittest

from promptlings import qr

GOLDEN = [
    ("HELLO WORLD", "M", 1, "f516d851861750f4"),
    ("http://192.168.178.42:51234/#t=q7XkP2vB9sLmN4rT8wYz1A", "M", 4, "ee4e2e86d9b451c6"),
    ("http://10.0.0.7:8765/#t=" + "a" * 150, "L", 8, "099afef3c1b6b9c5"),
]


def fingerprint(m):
    return hashlib.sha256("".join("1" if c else "0" for row in m for c in row).encode()).hexdigest()[:16]


class QrTest(unittest.TestCase):
    def test_golden_codes(self):
        for text, ecl, version, digest in GOLDEN:
            m = qr.encode(text, ecl)
            self.assertEqual(len(m), 17 + 4 * version)
            self.assertEqual(fingerprint(m), digest, text)

    def test_finder_patterns_and_timing(self):
        m = qr.encode("http://example.test/#t=abc")
        n = len(m)
        for ox, oy in ((0, 0), (n - 7, 0), (0, n - 7)):
            for i in range(7):
                for edge in ((ox + i, oy), (ox + i, oy + 6), (ox, oy + i), (ox + 6, oy + i)):
                    self.assertTrue(m[edge[1]][edge[0]])
            self.assertTrue(m[oy + 3][ox + 3])
        for i in range(8, n - 8):
            self.assertEqual(m[6][i], i % 2 == 0)
            self.assertEqual(m[i][6], i % 2 == 0)

    def test_format_info_is_valid_bch(self):
        m = qr.encode("format check", "M")
        bits = [m[i][8] for i in range(6)] + [m[7][8], m[8][8], m[8][7]] + [m[8][14 - i] for i in range(9, 15)]
        value = sum(int(b) << i for i, b in enumerate(bits)) ^ 0x5412
        self.assertEqual(value >> 13, 0b00)  # error correction level M
        self.assertEqual(qr._bch(value >> 10, 0x537, 10), value)

    def test_too_long(self):
        with self.assertRaises(ValueError):
            qr.encode("x" * 300)

    def test_terminal_rendering(self):
        text = "http://192.168.1.5:5000/#t=token"
        plain = qr.terminal(text, color=False)
        colored = qr.terminal(text)
        self.assertEqual(re.sub(r"\x1b\[[0-9;]*m", "", colored).count("\n"), plain.count("\n"))
        self.assertTrue(set(plain) <= set(" ▀▄█\n"))
        self.assertIn("\x1b[38;2;0;0;0;48;2;255;255;255m", colored)


    def test_svg_matches_matrix(self):
        text = "http://192.168.1.5:5000/#t=token"
        m = qr.encode(text)
        out = qr.svg(text)
        self.assertTrue(out.startswith("<svg") and out.endswith("</svg>"))
        self.assertIn(f'viewBox="0 0 {len(m) + 8} {len(m) + 8}"', out)
        self.assertEqual(out.count("h1v1h-1z"), sum(map(sum, m)))


if __name__ == "__main__":
    unittest.main()
