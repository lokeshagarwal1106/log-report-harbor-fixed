from __future__ import annotations

import unittest
from unittest import mock

from projects.scicode.layers import llm_judges


class EvaluationDateContractTests(unittest.TestCase):
    def test_explicit_workflow_date_is_used_verbatim(self) -> None:
        with mock.patch.dict(
            "os.environ", {"QCEVAL_EVALUATION_DATE": "2026-07-15"}, clear=False
        ):
            self.assertEqual("2026-07-15", llm_judges._evaluation_date_utc())

    def test_offset_timestamp_is_normalized_to_utc_date(self) -> None:
        with mock.patch.dict(
            "os.environ", {"QCEVAL_EVALUATION_DATE": "2026-07-15T23:30:00-02:00"},
            clear=False,
        ):
            self.assertEqual("2026-07-16", llm_judges._evaluation_date_utc())

    def test_malformed_environment_value_cannot_enter_prompt(self) -> None:
        with mock.patch.dict(
            "os.environ", {"QCEVAL_EVALUATION_DATE": "not-a-date"}, clear=False
        ):
            with self.assertRaisesRegex(ValueError, "QCEVAL_EVALUATION_DATE"):
                llm_judges._evaluation_date_utc()


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
