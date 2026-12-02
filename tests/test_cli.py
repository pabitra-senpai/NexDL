import unittest

from nexdl.cli import build_parser


class ParserTests(unittest.TestCase):
    def test_format_aliases(self) -> None:
        args = build_parser().parse_args(["-F", "audio", "--jobs", "4", "https://x"])
        self.assertEqual(args.format, "audio")
        self.assertEqual(args.jobs, 4)

    def test_print_field(self) -> None:
        args = build_parser().parse_args(["--print", "title", "https://x"])
        self.assertEqual(args.print_field, "title")

    def test_batch_file(self) -> None:
        args = build_parser().parse_args(["-a", "urls.txt"])
        self.assertEqual(args.batch_file, "urls.txt")
        self.assertIsNone(args.url)


if __name__ == "__main__":
    unittest.main()
