"""Exercise actual wheel unpacking, metadata mutation and repacking offline."""

from __future__ import annotations

import base64
import csv
import email.parser
import hashlib
import io
import json
import logging
import pathlib
import socket
import sys
import tomllib
import zipfile

import pytest
from packaging.requirements import Requirement

from variant_repack.commands.build import repack_variant
from variant_repack.commands.main import main

ARTIFACTS = pathlib.Path(__file__).resolve().parent / "artifacts"
TREE = ARTIFACTS / "packages" / "torch"
WHEEL = ARTIFACTS / "torch-2.15.0-py3-none-any.whl"
TAG = "py3-none-any"
with zipfile.ZipFile(WHEEL) as _archive:
    SOURCE = email.parser.BytesParser().parsebytes(
        _archive.read("torch-2.15.0.dist-info/METADATA")
    )
    SOURCE_WHEEL = _archive.read("torch-2.15.0.dist-info/WHEEL")
BASE_DEPS = sorted(SOURCE.get_all("Requires-Dist"))
PROVIDER = """
[variant.providers.nvidia]
requires = ["nvidia-variant-provider>=0.0.2,<1.0.0"]
"""


@pytest.fixture(autouse=True)
def deny_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Repacking fixtures must never download wheels or load provider services."""

    def fail_connect(*args: object, **kwargs: object) -> None:
        raise AssertionError("Network access is forbidden in fixture tests")

    monkeypatch.setattr(socket.socket, "connect", fail_connect)
    monkeypatch.setattr(socket, "create_connection", fail_connect)


def assert_record(archive: zipfile.ZipFile) -> None:
    record = next(n for n in archive.namelist() if n.endswith(".dist-info/RECORD"))
    rows = list(csv.reader(io.StringIO(archive.read(record).decode())))
    assert len(rows) == len(archive.namelist())
    assert {row[0] for row in rows} == set(archive.namelist())
    for name, digest, size in rows:
        if name == record:
            assert (digest, size) == ("", "")
        else:
            data = archive.read(name)
            expected = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(
                b"="
            )
            assert digest == "sha256=" + expected.decode()
            assert int(size) == len(data)


def test_torch_fixture_integrity() -> None:
    """Flit wheel matches sources and upstream requirements, with valid RECORD."""
    with zipfile.ZipFile(WHEEL) as archive:
        assert_record(archive)
        assert (
            archive.read("torch/__init__.py")
            == (TREE / "torch/__init__.py").read_bytes()
        )
        assert archive.read("torch-2.15.0.dist-info/WHEEL").startswith(
            b"Wheel-Version: 1.0"
        )
        upstream_bytes = (TREE / "upstream-metadata.txt").read_bytes()
        assert hashlib.sha256(upstream_bytes).hexdigest() == (
            "d62a4b24197d91c72e2ced62213f5dd9356f008e8c454f969c70ac11cb82417e"
        )
        upstream = email.parser.BytesParser().parsebytes(upstream_bytes)
        assert SOURCE["Name"] == upstream["Name"] == "torch"
        assert SOURCE["Version"] == upstream["Version"] == "2.15.0"
        assert {Requirement(d) for d in SOURCE.get_all("Requires-Dist")} == {
            Requirement(d) for d in upstream.get_all("Requires-Dist")
        }
        assert (
            SOURCE.get_payload().rstrip() == (TREE / "README.md").read_text().rstrip()
        )
        project = tomllib.loads((TREE / "pyproject.toml").read_text())
        assert project["build-system"]["build-backend"] == "flit_core.buildapi"


def repack(
    tmp_path: pathlib.Path,
    config: str = "",
    provider: str = PROVIDER,
    *,
    metadata_name: str | None = None,
    variant_name: str | None = None,
    expected_name: str = "torch",
    expected_deps: list[str] | None = None,
    expected_label: str = "null",
    input_flag: str = "--input_file",
    output_flag: str = "--output-directory",
    default_pyproject: bool = False,
    debug: bool = False,
) -> dict:
    """Repack the shared wheel; assert all unrelated content stays intact."""
    original = WHEEL.read_bytes()
    cfg = tmp_path / "config.toml"
    cfg.write_text(config)
    pyproject = tmp_path / "pyproject.toml"
    if "[variant.default-priorities]" not in provider:
        provider += '\n[variant.default-priorities]\nnamespace = ["nvidia"]\n'
    pyproject.write_text(provider)
    output = tmp_path / "output"
    output.mkdir()
    args = [
        input_flag,
        str(WHEEL),
        output_flag,
        str(output),
        "--pyproject-toml",
        str(pyproject),
        "--variant-config-toml",
        str(cfg),
    ]
    if metadata_name is not None:
        args += ["--metadata-config-name", metadata_name]
    if variant_name is not None:
        args += ["--variant-config-name", variant_name]
    if default_pyproject:
        start = args.index("--pyproject-toml")
        del args[start : start + 2]
    if debug:
        args.append("--debug")
    with pytest.MonkeyPatch.context() as patch:
        patch.chdir(tmp_path)
        patch.setattr(sys, "argv", ["variant_repack", "build", *args])
        logger = logging.getLogger("variant_repack.commands.build")
        patch.setattr(logger, "level", logging.INFO)
        main()
        assert logger.level == (logging.DEBUG if debug else logging.INFO)
    wheels = list(output.glob("*.whl"))
    stem = expected_name.replace("-", "_") + "-2.15.0"
    assert [p.name for p in wheels] == [f"{stem}-{TAG}-{expected_label}.whl"]
    with zipfile.ZipFile(wheels[0]) as archive:
        paths = [n for n in archive.namelist() if n.endswith(".dist-info/METADATA")]
        assert paths == [f"{stem}.dist-info/METADATA"]
        metadata = email.parser.BytesParser().parsebytes(archive.read(paths[0]))
        assert metadata["Name"] == expected_name
        assert metadata["Version"] == "2.15.0"
        assert metadata.get_all("Requires-Dist") == (
            BASE_DEPS if expected_deps is None else sorted(expected_deps)
        )
        assert metadata.get_payload() == SOURCE.get_payload()
        for header in set(SOURCE.keys()) - {"Name", "Version", "Requires-Dist"}:
            assert metadata.get_all(header) == SOURCE.get_all(header)
        assert (
            archive.read("torch/__init__.py")
            == (TREE / "torch/__init__.py").read_bytes()
        )
        assert archive.read(f"{stem}.dist-info/WHEEL") == SOURCE_WHEEL
        assert_record(archive)
        info = json.loads(archive.read(f"{stem}.dist-info/variant.json"))
    assert WHEEL.read_bytes() == original
    return info


def test_repack_without_selected_configs(tmp_path: pathlib.Path) -> None:
    """Omitted selectors preserve METADATA and produce the null variant."""
    info = repack(tmp_path)
    assert info["variants"] == {"null": {}}


@pytest.mark.parametrize("flag", ["normalize_package_name", "normalize_version"])
@pytest.mark.parametrize("enabled", [False, True])
def test_normalization_preserves_plain_torch(
    tmp_path: pathlib.Path, flag: str, enabled: bool
) -> None:
    """Each normalization flag alone, on or off, preserves the plain name/version."""
    repack(
        tmp_path,
        f"[metadata_configs.only]\n{flag} = {str(enabled).lower()}\n",
        metadata_name="only",
    )


def test_rename_package_to(tmp_path: pathlib.Path) -> None:
    """Explicit rename changes wheel identity and preserves dependencies."""
    repack(
        tmp_path,
        '[metadata_configs.only]\nrename_package_to = "fake-torch"\n',
        metadata_name="only",
        expected_name="fake-torch",
    )


def test_rename_config_package(tmp_path: pathlib.Path) -> None:
    """A file-wide package rename changes identity without changing requirements."""
    repack(
        tmp_path, '[rename_config]\ntorch = "fake-torch"\n', expected_name="fake-torch"
    )


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("nvidia-cudnn-cu13", "nvidia-cudnn"),
        ("nvidia-cusparselt-cu13", "nvidia-cusparselt"),
        ("nvidia-nccl-cu13", "nvidia-nccl"),
        ("nvidia-nvshmem-cu13", "nvidia-nvshmem"),
    ],
)
def test_rename_config_dependency(tmp_path: pathlib.Path, old: str, new: str) -> None:
    """One rename changes only its requirement name, preserving pin and marker."""
    expected = [
        new + d[len(old) :] if d.startswith(old + "==") else d for d in BASE_DEPS
    ]
    repack(tmp_path, f'[rename_config]\n{old} = "{new}"\n', expected_deps=expected)


def test_deps_remove_list(tmp_path: pathlib.Path) -> None:
    """Prefix removal deletes only matching requirements; all other fields survive."""
    repack(
        tmp_path,
        '[metadata_configs.only]\ndeps_remove_list = ["nvidia-cudnn"]\n',
        metadata_name="only",
        expected_deps=[d for d in BASE_DEPS if not d.startswith("nvidia-cudnn")],
    )


def test_deps_add_list(tmp_path: pathlib.Path) -> None:
    """Addition preserves the supplied extras, specifier and marker verbatim."""
    addition = "test-helper[fast]>=1; python_version >= '3.11'"
    repack(
        tmp_path,
        f'[metadata_configs.only]\ndeps_add_list = ["{addition}"]\n',
        metadata_name="only",
        expected_deps=[*BASE_DEPS, addition],
    )


@pytest.mark.parametrize("label", ["cu12", "cu13"])
def test_variant_label(tmp_path: pathlib.Path, label: str) -> None:
    """Custom label appears in filename and JSON; a fixed property is required."""
    info = repack(
        tmp_path,
        f'[variant_configs.only]\nvariant_label = "{label}"\n'
        'properties = [{namespace = "nvidia", '
        'feature = "cuda_version_lower_bound", value = "13.0"}]\n',
        variant_name="only",
        expected_label=label,
    )
    assert info["variants"] == {
        label: {"nvidia": {"cuda_version_lower_bound": ["13.0"]}},
    }


@pytest.mark.parametrize("version", ["12.0", "13.0"])
def test_variant_properties(tmp_path: pathlib.Path, version: str) -> None:
    """Properties alone generate the expected hash label and property JSON."""
    # The label is generated when only properties are configured.
    label = {"12.0": "177f5864", "13.0": "7eb51586"}[version]
    info = repack(
        tmp_path,
        "[variant_configs.only]\nproperties = ["
        '{namespace = "nvidia", feature = "cuda_version_lower_bound", '
        f'value = "{version}"}}]\n',
        provider=PROVIDER,
        variant_name="only",
        expected_label=label,
    )
    assert info["variants"] == {
        label: {"nvidia": {"cuda_version_lower_bound": [version]}},
    }


def test_provider_requires(tmp_path: pathlib.Path) -> None:
    """Provider requirement and its environment marker survive verbatim in JSON."""
    requirement = (
        "nvidia-variant-provider>=0.0.2,<1.0.0; "
        "platform_system == 'Linux' or platform_system == 'Windows'"
    )
    info = repack(
        tmp_path,
        provider=f'[variant.providers.nvidia]\nrequires = ["{requirement}"]\n',
    )
    assert info["providers"]["nvidia"]["requires"] == [requirement]


def test_provider_plugin_api(tmp_path: pathlib.Path) -> None:
    """Explicit plugin API is copied to JSON without mutating wheel METADATA."""
    plugin = "nvidia_variant_provider.plugin:NvidiaVariantPlugin"
    info = repack(tmp_path, provider=PROVIDER + f'plugin-api = "{plugin}"\n')
    assert info["providers"]["nvidia"]["plugin-api"] == plugin


def test_namespace_priority(tmp_path: pathlib.Path) -> None:
    """Namespace preference is copied to JSON without mutating wheel METADATA."""
    info = repack(
        tmp_path,
        provider=PROVIDER + '\n[variant.default-priorities]\nnamespace = ["nvidia"]\n',
    )
    assert info["default-priorities"] == {"namespace": ["nvidia"]}


@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize(
    ("flag", "name", "version", "normalized_name", "normalized_version"),
    [
        ("normalize_package_name", "torch-cu13", "2.15.0", "torch", "2.15.0"),
        ("normalize_package_name", "torch_cpu", "2.15.0", "torch", "2.15.0"),
        ("normalize_version", "torch", "2.15.0+cu13", "torch", "2.15.0"),
    ],
)
def test_normalization_strips_suffix_in_isolation(
    tmp_path: pathlib.Path,
    flag: str,
    name: str,
    version: str,
    normalized_name: str,
    normalized_version: str,
    enabled: bool,
) -> None:
    """Exercise suffixes on extracted metadata without building another wheel."""
    dist_info = tmp_path / f"{name.replace('-', '_')}-{version}.dist-info"
    dist_info.mkdir()
    with zipfile.ZipFile(WHEEL) as archive:
        data = archive.read("torch-2.15.0.dist-info/METADATA")
    data = data.replace(b"Name: torch\n", f"Name: {name}\n".encode(), 1)
    data = data.replace(b"Version: 2.15.0\n", f"Version: {version}\n".encode(), 1)
    metadata_path = dist_info / "METADATA"
    metadata_path.write_bytes(data)
    config = tmp_path / "config.toml"
    config.write_text(f"[metadata_configs.only]\n{flag} = {str(enabled).lower()}\n")
    repack_variant("only", None, config, metadata_path)
    paths = list(tmp_path.glob("*.dist-info/METADATA"))
    assert len(paths) == 1
    result = email.parser.BytesParser().parsebytes(paths[0].read_bytes())
    assert result["Name"] == (normalized_name if enabled else name)
    assert result["Version"] == (normalized_version if enabled else version)
    assert sorted(result.get_all("Requires-Dist")) == BASE_DEPS
    assert result.get_payload() == SOURCE.get_payload()


@pytest.mark.parametrize("flag", ["-i", "--input_file"])
def test_cli_input_option(tmp_path: pathlib.Path, flag: str) -> None:
    """Each input spelling reads the shared fixture and produces an intact variant."""
    repack(tmp_path, input_flag=flag)


@pytest.mark.parametrize("flag", ["-o", "--output-directory"])
def test_cli_output_option(tmp_path: pathlib.Path, flag: str) -> None:
    """Each output spelling writes exactly one wheel to the specified directory."""
    repack(tmp_path, output_flag=flag)


def test_cli_default_pyproject(tmp_path: pathlib.Path) -> None:
    """Omitting --pyproject-toml loads pyproject.toml from the working directory."""
    repack(tmp_path, default_pyproject=True)


def test_cli_debug(tmp_path: pathlib.Path) -> None:
    """--debug enables DEBUG logging while preserving the repacked wheel contents."""
    repack(tmp_path, debug=True)


def test_cli_metadata_config_selection(tmp_path: pathlib.Path) -> None:
    """--metadata-config-name applies only the selected table, ignoring other tables."""
    repack(
        tmp_path,
        '[metadata_configs.unselected]\nrename_package_to = "wrong-name"\n'
        '[metadata_configs.selected]\nrename_package_to = "selected-name"\n',
        metadata_name="selected",
        expected_name="selected-name",
    )


def test_cli_variant_config_selection(tmp_path: pathlib.Path) -> None:
    """--variant-config-name uses only the selected table; the other is not applied."""
    info = repack(
        tmp_path,
        '[variant_configs.unselected]\nvariant_label = "wrong"\n'
        "[variant_configs.selected]\nproperties = []\n",
        variant_name="selected",
    )
    assert info["variants"] == {"null": {}}


@pytest.mark.parametrize("selector", ["metadata_name", "variant_name"])
def test_cli_unknown_config_selection(tmp_path: pathlib.Path, selector: str) -> None:
    """An unknown selected table raises KeyError rather than silently doing nothing."""
    with pytest.raises(KeyError, match="not found"):
        repack(tmp_path, **{selector: "missing"})
