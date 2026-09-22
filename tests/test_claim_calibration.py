import unittest

from backend.citations.calibration import calibration_metrics


class ClaimCalibrationTests(unittest.TestCase):
    def test_reports_confusion_accuracy_and_per_verdict_metrics(self):
        report = calibration_metrics([
            {"expected": "supported", "status": "supported"},
            {"expected": "supported", "status": "uncertain"},
            {"expected": "contradicted", "status": "contradicted"},
            {"expected": "uncertain", "status": "supported"},
        ])

        self.assertEqual(report["records"], 4)
        self.assertEqual(report["correct"], 2)
        self.assertEqual(report["accuracy"], 0.5)
        self.assertEqual(report["confusion"]["supported"]["uncertain"], 1)
        self.assertEqual(report["per_verdict"]["supported"]["precision"], 0.5)
        self.assertEqual(report["per_verdict"]["supported"]["recall"], 0.5)

    def test_rejects_unlabeled_or_unknown_verdicts(self):
        with self.assertRaises(ValueError):
            calibration_metrics([{"expected": "supported", "status": "unknown"}])
