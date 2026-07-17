from __future__ import annotations

import unittest

from qceval.registry import registered


class SciCodeLayerRegistrationTests(unittest.TestCase):
    def test_source_suitability_is_reviewer_only(self):
        # Importing this package is how Auto QC composes the SciCode layer set.
        import projects.scicode.layers  # noqa: F401

        names = {layer.name for layer in registered()}
        self.assertNotIn("source_suitability", names)
        self.assertIn("rubric_source_fidelity", names)
        self.assertIn("verifier_source_fidelity", names)
        self.assertIn("instruction_captures_novelty", names)
        self.assertIn("instruction_vs_source", names)


if __name__ == "__main__":
    unittest.main()
