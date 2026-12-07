import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from scripts.semantic_coverage_audit import audit_directory, compare_to_baseline
from tests.unit.real_data import C01_DIR, c01_files, real_ddd_files


ROOT_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DDD_DIR = os.path.join(ROOT_DIR, "DDD")
BASELINE_PATH = os.path.join(ROOT_DIR, "scripts", "semantic_coverage_report.json")
#: The C01 samples have their own baseline: the private one is never touched.
#: Regenerate after an intentional change with
#: ``scripts/semantic_coverage_audit.py --ddd-dir tests/c01/samples
#: --output tests/c01/semantic_coverage.json``.
C01_BASELINE_PATH = os.path.join(C01_DIR, "semantic_coverage.json")


class TestRealSemanticCoverage(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        if not real_ddd_files():
            raise unittest.SkipTest("No private DDD fixtures found")
        if not os.path.exists(BASELINE_PATH):
            raise unittest.SkipTest("Semantic coverage baseline not found")

    def test_real_ddd_unparsed_bytes_do_not_regress(self):
        with open(BASELINE_PATH, "r", encoding="utf-8") as handle:
            baseline = json.load(handle)

        metrics = audit_directory(DDD_DIR)
        comparison = compare_to_baseline(metrics, baseline)

        self.assertTrue(comparison["passed"], comparison)


class TestC01SemanticCoverage(unittest.TestCase):
    """The committed C01 samples against their own committed baseline."""

    def test_c01_unparsed_bytes_do_not_regress(self):
        self.assertEqual(len(c01_files()), 6, "the six C01 samples must be present")
        with open(C01_BASELINE_PATH, "r", encoding="utf-8") as handle:
            baseline = json.load(handle)

        metrics = audit_directory(os.path.join(C01_DIR, "samples"))
        comparison = compare_to_baseline(metrics, baseline)

        self.assertTrue(comparison["passed"], comparison)
        # every sample is decoded to the last byte today: keep it that way
        for name, info in metrics.items():
            self.assertEqual(info["unparsed_bytes"], 0, name)
            self.assertEqual(info["semantic_debt_bytes"], 0, name)


if __name__ == "__main__":
    unittest.main()
