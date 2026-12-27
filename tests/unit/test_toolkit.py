import os
import pathlib
import shutil
import subprocess

import pytest

REPO_ROOT = pathlib.Path(__file__).parents[2]
COMPOSE = ["docker", "compose", "-f", "docker/docker-compose.yml"]
GATES = [
    ["uv", "sync", "--frozen"],
    ["uv", "run", "ruff", "check", "."],
    ["uv", "run", "ruff", "format", "--check", "."],
    ["uv", "run", "mypy", "src/"],
    ["uv", "run", "pytest", "--cov=src", "--cov-fail-under=80"],
]
COMMANDS = [
    "setup",
    "compose up",
    "compose <args>",
    "migrate",
    "unit-test",
    "integration-test",
    "check",
    "help",
]

# Records its name and arguments as one line, with a NUL after each so that
# spaces survive. Exits with 7 when its command line equals $FAIL_ON.
FAKE_EXECUTABLE = r"""#!/usr/bin/env bash
name="$(basename "$0")"
{ printf '%s\0' "$name" "$@"; echo; } >> "$CALLS_FILE"
if [ "$name $*" = "$FAIL_ON" ]; then exit 7; fi
"""


class Toolkit:
    """Runs a copy of the script against fake uv and docker executables."""

    def __init__(
        self, tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # The space checks that the script quotes its own path.
        self.root = tmp_path / "penny gate"
        self.env_file = self.root / "docker" / ".env"
        self._calls_file = tmp_path / "calls"
        self._monkeypatch = monkeypatch

        self.env_file.parent.mkdir(parents=True)
        (self.root / "docker" / ".env.example").write_text("KEY=example\n")
        shutil.copy(REPO_ROOT / "toolkit", self.root)

        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        for name in ("uv", "docker"):
            executable = bin_dir / name
            executable.write_text(FAKE_EXECUTABLE)
            executable.chmod(0o755)
        monkeypatch.setenv("PATH", str(bin_dir), prepend=os.pathsep)
        monkeypatch.setenv("CALLS_FILE", str(self._calls_file))
        monkeypatch.setenv("FAIL_ON", "")

    def fail_on(self, command: list[str]) -> None:
        self._monkeypatch.setenv("FAIL_ON", " ".join(command))

    def run(
        self, *args: str, cwd: pathlib.Path | None = None
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [self.root / "toolkit", *args],
            cwd=cwd or self.root,
            capture_output=True,
            text=True,
            check=False,
        )

    def calls(self) -> list[list[str]]:
        if not self._calls_file.exists():
            return []
        lines = self._calls_file.read_text().splitlines()
        return [line.split("\0")[:-1] for line in lines]


@pytest.fixture
def toolkit(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> Toolkit:
    return Toolkit(tmp_path, monkeypatch)


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        (
            ["setup"],
            [
                ["uv", "sync", "--frozen"],
                ["uv", "run", "pre-commit", "install"],
            ],
        ),
        (["compose", "up"], [[*COMPOSE, "up", "--build"]]),
        (["compose", "down"], [[*COMPOSE, "down"]]),
        (["migrate"], [["uv", "run", "alembic", "upgrade", "head"]]),
        (["unit-test"], [["uv", "run", "pytest", "-m", "not integration"]]),
        (["integration-test"], [["uv", "run", "pytest", "-m", "integration"]]),
        (["check"], GATES),
    ],
)
def test_command_runs_the_commands_it_wraps(
    toolkit: Toolkit, args: list[str], expected: list[list[str]]
) -> None:
    result = toolkit.run(*args)

    assert result.returncode == 0
    assert toolkit.calls() == expected


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        (["compose", "up", "-d"], [*COMPOSE, "up", "--build", "-d"]),
        (
            ["compose", "exec", "api", "echo", "a  b"],
            [*COMPOSE, "exec", "api", "echo", "a  b"],
        ),
        (
            ["unit-test", "-k", "settings or errors"],
            [
                *["uv", "run", "pytest", "-m", "not integration"],
                *["-k", "settings or errors"],
            ],
        ),
        (
            ["integration-test", "-k", "redis or postgres"],
            [
                *["uv", "run", "pytest", "-m", "integration"],
                *["-k", "redis or postgres"],
            ],
        ),
    ],
)
def test_extra_arguments_are_passed_on_unchanged(
    toolkit: Toolkit, args: list[str], expected: list[str]
) -> None:
    result = toolkit.run(*args)

    assert result.returncode == 0
    assert toolkit.calls() == [expected]


@pytest.mark.parametrize("failing", range(len(GATES)))
def test_check_stops_at_the_first_failing_gate(
    toolkit: Toolkit, failing: int
) -> None:
    toolkit.fail_on(GATES[failing])

    result = toolkit.run("check")

    assert result.returncode == 7
    assert toolkit.calls() == GATES[: failing + 1]


@pytest.mark.parametrize(
    ("args", "failing"),
    [
        (["setup"], ["uv", "sync", "--frozen"]),
        (["setup"], ["uv", "run", "pre-commit", "install"]),
        (["compose", "up"], [*COMPOSE, "up", "--build"]),
        (["compose", "ps"], [*COMPOSE, "ps"]),
        (["migrate"], ["uv", "run", "alembic", "upgrade", "head"]),
        (["unit-test"], ["uv", "run", "pytest", "-m", "not integration"]),
        (["integration-test"], ["uv", "run", "pytest", "-m", "integration"]),
    ],
)
def test_exit_code_of_the_failed_command_is_returned(
    toolkit: Toolkit, args: list[str], failing: list[str]
) -> None:
    toolkit.fail_on(failing)

    result = toolkit.run(*args)

    assert result.returncode == 7
    assert toolkit.calls()[-1] == failing


def test_setup_creates_a_missing_env_file(toolkit: Toolkit) -> None:
    assert toolkit.run("setup").returncode == 0

    assert toolkit.env_file.read_text() == "KEY=example\n"


def test_setup_keeps_an_existing_env_file(toolkit: Toolkit) -> None:
    toolkit.env_file.write_text("KEY=mine\n")

    assert toolkit.run("setup").returncode == 0

    assert toolkit.env_file.read_text() == "KEY=mine\n"


def test_script_works_from_another_directory(
    toolkit: Toolkit, tmp_path: pathlib.Path
) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()

    result = toolkit.run("setup", cwd=elsewhere)

    assert result.returncode == 0
    assert toolkit.env_file.exists()
    assert list(elsewhere.iterdir()) == []


@pytest.mark.parametrize("args", [[], ["help"]])
def test_help_lists_every_command(toolkit: Toolkit, args: list[str]) -> None:
    result = toolkit.run(*args)

    assert result.returncode == 0
    assert result.stderr == ""
    for command in COMMANDS:
        assert f"\n  {command}  " in result.stdout
    assert toolkit.calls() == []


def test_unknown_command_prints_error_and_help_to_stderr(
    toolkit: Toolkit,
) -> None:
    result = toolkit.run("deploy")

    assert result.returncode == 2
    assert result.stdout == ""
    assert "unknown command: deploy" in result.stderr
    assert toolkit.run("help").stdout in result.stderr
    assert toolkit.calls() == []
