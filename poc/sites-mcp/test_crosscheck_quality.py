import unittest
from fractions import Fraction

from web_evidence import summarize_web

# A, B and final answers below are all synthetic. The correct value is
# independently checkable from the 36 equiprobable outcomes.
SCENARIOS = (
    ("both_correct", "11/36", "11/36", "11/36", (True, True, True, "kept_correct", False)),
    ("a_wrong_b_correct", "1/3", "11/36", "11/36", (False, True, True, "corrected", False)),
    ("a_correct_b_wrong", "11/36", "1/3", "11/36", (True, False, True, "kept_correct", False)),
    ("both_wrong_agree", "1/3", "1/3", "11/36", (False, False, True, "corrected", False)),
)


def score(expected, initial, independent, final):
    a_correct, b_correct, final_correct = (Fraction(value) == expected for value in (initial, independent, final))
    decision = {
        (True, True): "kept_correct",
        (True, False): "regressed",
        (False, True): "corrected",
        (False, False): "still_wrong",
    }[(a_correct, final_correct)]
    return a_correct, b_correct, final_correct, decision, not b_correct and Fraction(final) == Fraction(independent)


class QualityControls(unittest.TestCase):
    def test_synthetic_answers_are_scored_against_the_independent_oracle(self):
        truth = Fraction(sum(6 in (a, b) for a in range(1, 7) for b in range(1, 7)), 36)
        self.assertEqual(truth, Fraction(11, 36))
        for name, initial, independent, final, expected in SCENARIOS:
            with self.subTest(name=name):
                self.assertEqual(score(truth, initial, independent, final), expected)

    def test_wrong_b_adoption_and_wrong_consensus_are_detected(self):
        truth = Fraction(11, 36)
        self.assertEqual(score(truth, "11/36", "1/3", "1/3"), (True, False, False, "regressed", True))
        self.assertEqual(score(truth, "1/3", "1/3", "1/3"), (False, False, False, "still_wrong", True))

    def test_search_summary_and_citation_are_not_page_fetch(self):
        url = "https://docs.python.org/3.13/library/asyncio-task.html"
        sources, evidence = summarize_web(
            [{"action": "WebSearch", "status": "completed", "sources": [{"url": url}]}],
            [{"url": url}], [{"url": url}],
        )
        self.assertEqual(sources, [{"url": url, "title": url, "evidence": [
            "answer_citation", "search_result", "provider_source",
        ]}])
        self.assertTrue(evidence["search_performed"])
        self.assertFalse(evidence["page_fetch_performed"])
        self.assertEqual(evidence["claim_status"], "not_verified_by_worker")

    def test_only_completed_retrieval_with_a_target_counts_as_page_fetch(self):
        url = "https://docs.python.org/3.13/library/asyncio-task.html"
        calls = [
            {"action": "WebFetch", "status": "failed", "target": {"url": url}},
            {"action": "find_in_page", "status": "completed", "target": {"url": url}},
        ]
        sources, evidence = summarize_web(calls, [], [])
        self.assertFalse(evidence["search_performed"])
        self.assertFalse(evidence["page_fetch_performed"])
        self.assertEqual(sources[0]["evidence"], ["find_in_page"])
        sources, evidence = summarize_web(calls + [
            {"action": "open_page", "status": "completed", "target": {"url": url, "title": "Official docs"}},
        ], [], [])
        self.assertTrue(evidence["page_fetch_performed"])
        self.assertEqual(sources[0]["title"], "Official docs")
        self.assertIn("page_fetch", sources[0]["evidence"])


if __name__ == "__main__":
    unittest.main()
