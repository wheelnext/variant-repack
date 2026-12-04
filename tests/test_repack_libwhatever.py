"""Repack the libwhatever-cu12 fixture through the CLI with both renames enabled."""

import pathlib
import sys
import tomllib
from zipfile import ZipFile

import pytest
from packaging.metadata import Metadata
from packaging.requirements import Requirement
from variantlib.variant_dist_info import VariantDistInfo

from tests.wheel_checks import assert_record
from variant_repack.commands.main import main

pytestmark = pytest.mark.usefixtures("deny_network")

ARTIFACTS = pathlib.Path(__file__).parent / "artifacts"
PROJECT = ARTIFACTS / "packages/libwhatever-cu12"
SOURCE = ARTIFACTS / "libwhatever_cu12-9.29.0.40-py3-none-any.whl"
OLD_INFO = "libwhatever_cu12-9.29.0.40.dist-info"
NEW_INFO = "libwhatever-9.29.0.40.dist-info"
MODULE = "libwhatever_cu12/__init__.py"


def test_fixture_matches_project():
    project = tomllib.loads((PROJECT / "pyproject.toml").read_text())["project"]
    with ZipFile(SOURCE) as archive:
        metadata = Metadata.from_email(archive.read(f"{OLD_INFO}/METADATA"))
        assert metadata.name == project["name"] == "libwhatever-cu12"
        assert str(metadata.version) == project["version"] == "9.29.0.40"
        assert project["dependencies"] == ["lib-smthg-else-cu12==12.1.2"]
        assert metadata.requires_dist == [Requirement("lib-smthg-else-cu12==12.1.2")]
        assert archive.read(MODULE) == (PROJECT / MODULE).read_bytes()
        assert_record(archive)


def test_rename_distribution_and_pinned_dependency(tmp_path, monkeypatch):
    config = tmp_path / "config.toml"
    config.write_text(
        '[variant.default-priorities]\nnamespace = ["device"]\n'
        '[variant.providers.device]\nrequires = ["device-provider"]\n'
        '[variant_configs.cuda12]\nvariant_label = "cuda12"\n'
        'properties = [{namespace="device", feature="runtime_version", '
        'value="12.0"}]\n'
        '[rename_config]\nlibwhatever-cu12 = "libwhatever"\n'
        'lib-smthg-else-cu12 = "lib-smthg-else"\n'
    )
    original = SOURCE.read_bytes()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "variant_repack",
            "build",
            "-i",
            str(SOURCE),
            "-o",
            str(tmp_path),
            "--config",
            str(config),
            "--variant-config-name",
            "cuda12",
        ],
    )
    main()
    output = tmp_path / "libwhatever-9.29.0.40-py3-none-any-cuda12.whl"
    assert list(tmp_path.glob("*.whl")) == [output]
    with ZipFile(output) as archive, ZipFile(SOURCE) as source:
        expected = {
            name.replace(OLD_INFO + "/", NEW_INFO + "/") for name in source.namelist()
        }
        assert set(archive.namelist()) == expected | {f"{NEW_INFO}/variant.json"}
        metadata = Metadata.from_email(archive.read(f"{NEW_INFO}/METADATA"))
        assert metadata.name == "libwhatever"
        assert str(metadata.version) == "9.29.0.40"
        assert metadata.requires_dist == [Requirement("lib-smthg-else==12.1.2")]
        assert archive.read(MODULE) == source.read(MODULE)
        assert archive.read(f"{NEW_INFO}/WHEEL") == source.read(f"{OLD_INFO}/WHEEL")
        VariantDistInfo(
            archive.read(f"{NEW_INFO}/variant.json"), expected_label="cuda12"
        )
        assert_record(archive)
    assert SOURCE.read_bytes() == original
