"""Run the study and relevant existing tests with the same temporary DB from the first import."""

import os
import tempfile
from pathlib import Path

from tools.run_isolated_tests import configure


def main():
    root = Path(__file__).resolve().parents[2]
    scratch = configure(root)
    # tests/conftest.py imports quota/session before test_compress_v2 switches to this path.
    os.environ["AGENT_HUB_DB"] = str(Path(tempfile.gettempdir()) / "agent_hub_compress_v2_test.db")
    import pytest

    return pytest.main(
        [
            "-q",
            "--tb=short",
            "-o",
            f"cache_dir={scratch / 'pytest-cache'}",
            "tests/test_compress_v2.py",
            "tests/test_tool_approval.py",
            "research/context03",
        ]
    )


if __name__ == "__main__":
    raise SystemExit(main())
