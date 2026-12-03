"""Verify command dispatch and CLI options using the shared Flit-built wheel."""

from __future__ import annotations

import hashlib
import pathlib
import shutil
import subprocess
import sys
import zipfile

import pytest

from variant_repack import __version__
from variant_repack.commands.main import main

WHEEL = (
    pathlib.Path(__file__).resolve().parent / "artifacts/torch-2.15.0-py3-none-any.whl"
)


def run_cli(monkeypatch: pytest.MonkeyPatch, *args: str) -> None:
    """Use the console entry point's dispatcher and real command implementations."""
    monkeypatch.setattr(sys, "argv", ["variant_repack", *args])
    main()


@pytest.mark.parametrize("flag", ["-v", "--version"])
def test_cli_version(flag: str) -> None:
    """The installed executable prints the installed package version and exits zero."""
    executable = pathlib.Path(sys.executable).parent / "variant_repack"
    result = subprocess.run(  # noqa: S603 -- installed CLI, fixed test arguments
        [str(executable), flag], capture_output=True, text=True, check=True
    )
    assert result.stdout.strip() == f"variant_repack version: {__version__}"


@pytest.mark.parametrize("flag", ["-h", "--help"])
@pytest.mark.parametrize(
    "command", [None, "build", "dump-metadata", "create-project-index"]
)
def test_cli_help(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    command: str | None,
    flag: str,
) -> None:
    """Each command's help spelling displays usage and exits successfully."""
    with pytest.raises(SystemExit) as error:
        run_cli(monkeypatch, *([] if command is None else [command]), flag)
    assert error.value.code == 0
    assert "usage:" in capsys.readouterr().out


@pytest.mark.parametrize("flag", ["-f", "--file"])
def test_dump_file(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    flag: str,
) -> None:
    """Each file option prints the fixture's entire METADATA verbatim."""
    run_cli(monkeypatch, "dump-metadata", flag, str(WHEEL))
    with zipfile.ZipFile(WHEEL) as archive:
        assert (
            capsys.readouterr().out
            == archive.read("torch-2.15.0.dist-info/METADATA").decode()
        )


def test_dump_only_deps(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """--only-deps prints all Requires-Dist lines and no other metadata or body."""
    run_cli(monkeypatch, "dump-metadata", "--file", str(WHEEL), "--only-deps")
    with zipfile.ZipFile(WHEEL) as archive:
        source = archive.read("torch-2.15.0.dist-info/METADATA").decode()
    assert capsys.readouterr().out == "".join(
        line
        for line in source.splitlines(keepends=True)
        if line.startswith("Requires-Dist:")
    )


@pytest.mark.parametrize("flag", ["-d", "--directory"])
def test_dump_directory(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    flag: str,
) -> None:
    """Each directory option prints the wheel heading followed by its METADATA."""
    shutil.copyfile(WHEEL, tmp_path / WHEEL.name)
    run_cli(monkeypatch, "dump-metadata", flag, str(tmp_path))
    with zipfile.ZipFile(WHEEL) as archive:
        source = archive.read("torch-2.15.0.dist-info/METADATA").decode()
    assert capsys.readouterr().out == f"\n# {WHEEL.name}\n{source}"


@pytest.mark.parametrize("flag", ["-d", "--directory"])
def test_index_directory(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    flag: str,
) -> None:
    """Each index directory option writes a wheel link with the correct SHA-256."""
    shutil.copyfile(WHEEL, tmp_path / WHEEL.name)
    run_cli(monkeypatch, "create-project-index", flag, str(tmp_path))
    html = (tmp_path / "index.html").read_text()
    assert WHEEL.name in html
    assert hashlib.sha256(WHEEL.read_bytes()).hexdigest() in html


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["unknown-command"],
        ["build"],
        ["dump-metadata"],
        ["dump-metadata", "--file", "a.whl", "--directory", "."],
        ["create-project-index"],
    ],
)
def test_cli_usage_errors(monkeypatch: pytest.MonkeyPatch, args: list[str]) -> None:
    """Missing commands/required arguments and conflicting dump inputs exit two."""
    with pytest.raises(SystemExit) as error:
        run_cli(monkeypatch, *args)
    assert error.value.code == 2
