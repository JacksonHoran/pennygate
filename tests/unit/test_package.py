from importlib import metadata

import pennygate


def test_version_matches_installed_package_metadata() -> None:
    assert pennygate.__version__ == metadata.version("pennygate")
