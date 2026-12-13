from __future__ import annotations

import unittest

from report_stats.cli import main


class SmokeTest(unittest.TestCase):
    def test_cli_without_args_returns_2(self) -> None:
        self.assertEqual(main([]), 2)


if __name__ == "__main__":
    unittest.main()

