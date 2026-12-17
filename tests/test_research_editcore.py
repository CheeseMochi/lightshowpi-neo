"""Runs the CSV editor's Node tests (tests/js/editcore.test.js); skipped without node."""
import os
import shutil
import subprocess

import pytest

pytestmark = pytest.mark.unit
HERE = os.path.dirname(os.path.abspath(__file__))


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_editcore_in_node():
    result = subprocess.run(["node", os.path.join(HERE, "js", "editcore.test.js")],
                            capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stdout + result.stderr
