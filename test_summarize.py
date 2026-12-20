import unittest

from summarize import source_match


class SourceMatchTests(unittest.TestCase):
    source = "VN-Index tăng 0,28% khi đóng cửa, sau khi giảm mạnh trong phiên sáng."

    def check(self, prediction):
        return source_match("Bản tin nguồn", prediction, [self.source])

    def test_exact_sentence(self):
        self.assertEqual(self.check(self.source), self.source)

    def test_same_number_wrong_index(self):
        self.assertIsNone(self.check(self.source.replace("VN-Index", "VN30-Index")))

    def test_same_number_wrong_direction(self):
        self.assertIsNone(self.check(self.source.replace("tăng 0,28%", "giảm 0,28%")))

    def test_extra_unverified_numeric_claim_blocks_entire_candidate(self):
        for suffix in (" Nasdaq tăng 9% trong phiên.", " Nasdaq tăng hai phần trăm.", " Nasdaq tăng 9%"):
            with self.subTest(suffix=suffix):
                self.assertIsNone(self.check(self.source + suffix))

    def test_anaphoric_numbers_are_not_publishable_as_standalone(self):
        ambiguous = "Chỉ số này giảm 2% khi đóng cửa phiên giao dịch."
        self.assertIsNone(source_match("Bản tin nguồn", ambiguous, [ambiguous]))

    def test_canonical_index_numbers_do_not_mask_other_claims(self):
        evidence = "S&P 500 chốt phiên giảm 1,38% sau biến động ở nhóm công nghệ."
        self.assertEqual(source_match("Bản tin nguồn", evidence, [evidence]), evidence)
        self.assertIsNone(source_match("Bản tin nguồn", evidence.replace("1,38", "1,83"), [evidence]))
