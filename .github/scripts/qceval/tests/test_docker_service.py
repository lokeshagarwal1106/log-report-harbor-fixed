from __future__ import annotations

import unittest
from unittest import mock

from qceval.services.docker import DockerService


class DockerServiceTimeoutTests(unittest.TestCase):
    def test_default_command_timeout_is_three_hours(self) -> None:
        service = DockerService()

        with mock.patch("qceval.services.docker.subprocess.run") as run:
            run.return_value = mock.Mock(returncode=0, stdout="", stderr="")
            service._run(["docker", "info"])

        run.assert_called_once_with(
            ["docker", "info"],
            capture_output=True,
            text=True,
            timeout=3 * 60 * 60,
        )


if __name__ == "__main__":
    unittest.main()
