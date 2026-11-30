import os
import unittest

import _runtime_isolation  # noqa: F401
import price_guardian


class RuntimeIsolationTest(unittest.TestCase):
    def test_anomaly_log_never_points_to_project_file_during_tests(self):
        real = os.path.join(price_guardian.BASE_DIR, "anomalias_detectadas.json")
        self.assertNotEqual(os.path.abspath(price_guardian.ANOMALY_LOG_FILE), os.path.abspath(real))


if __name__ == "__main__":
    unittest.main()
