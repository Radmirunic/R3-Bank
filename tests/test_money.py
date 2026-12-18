from unittest import TestCase, main

from money import fmt_kzt, parse_amount, to_tenge


class KztTests(TestCase):
    def test_round_trip(self):
        self.assertEqual(parse_amount("233.09"), 23309)
        self.assertEqual(to_tenge(23309), 233.09)
        self.assertEqual(fmt_kzt(15000050), "150 000,50 ₸")

    def test_limits(self):
        self.assertEqual(parse_amount("50000"), 5000000)
        for raw in ("0", "0.99", "1.001", "10000000.01", "NaN", "abc"):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                parse_amount(raw)


if __name__ == "__main__":
    main()
