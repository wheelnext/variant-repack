from __future__ import annotations

import email.parser
import textwrap
from typing import TYPE_CHECKING

import pytest
from frozendict import frozendict

from variant_repack.commands.build import read_rename_config
from variant_repack.commands.build import rename_requirement
from variant_repack.commands.build import repack_variant

if TYPE_CHECKING:
    import pathlib


def write_config(tmp_path: pathlib.Path, body: str) -> pathlib.Path:
    cfg = tmp_path / "config.toml"
    cfg.write_text(textwrap.dedent(body))
    return cfg


def test_read_rename_config_canonicalizes_keys(tmp_path: pathlib.Path) -> None:
    cfg = write_config(
        tmp_path,
        """
        [rename_config]
        "NVIDIA_CuBLAS.cu12" = "nvidia-cublas"
        nvidia-nvjitlink-cu12 = "nvidia-nvjitlink"
        """,
    )
    assert read_rename_config(cfg) == {
        "nvidia-cublas-cu12": "nvidia-cublas",
        "nvidia-nvjitlink-cu12": "nvidia-nvjitlink",
    }


def test_read_rename_config_is_optional(tmp_path: pathlib.Path) -> None:
    cfg = write_config(tmp_path, "[metadata_configs.default]\n")
    assert read_rename_config(cfg) == {}


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ('a = "a"', "renamed to itself"),
        ('A_b = "x"\na-B = "y"', "listed twice"),
        ('a = "b"\nb = "c"', "map 'a' directly"),
        ('a = "not a name"', "not a valid package name"),
        ("a = 1", "not a valid package name"),
        ('zope.interface = "x"', "quote package names that contain dots"),
    ],
)
def test_read_rename_config_rejects(
    tmp_path: pathlib.Path, body: str, message: str
) -> None:
    cfg = write_config(tmp_path, f"[rename_config]\n{body}\n")
    with pytest.raises(ValueError, match=message):
        read_rename_config(cfg)


RENAMES = frozendict({"nvidia-cublas-cu12": "nvidia-cublas"})


@pytest.mark.parametrize(
    ("dependency", "expected"),
    [
        ("nvidia-cublas-cu12", "nvidia-cublas"),
        ("NVIDIA_CUBLAS_CU12==12.9.1.4", "nvidia-cublas==12.9.1.4"),
        # everything after the name is kept byte for byte
        (
            "nvidia-cublas-cu12[extra]<13,>=12; platform_system == 'Linux'",
            "nvidia-cublas[extra]<13,>=12; platform_system == 'Linux'",
        ),
        ("nvidia-cublas-cu12 (>=12)", "nvidia-cublas (>=12)"),
        ("nvidia-cublas-cu12 @ https://x/y.whl", "nvidia-cublas @ https://x/y.whl"),
        # variant markers, which `packaging` cannot parse
        (
            "nvidia-cublas-cu12==12.9; 'nvidia' in variant_namespaces",
            "nvidia-cublas==12.9; 'nvidia' in variant_namespaces",
        ),
        # not renamed: returned byte for byte, even a prefix match
        (
            "nvidia-cublas-cu12x>=1;  python_version>'3'",
            "nvidia-cublas-cu12x>=1;  python_version>'3'",
        ),
        ("numpy", "numpy"),
    ],
)
def test_rename_requirement(dependency: str, expected: str) -> None:
    assert rename_requirement(dependency, RENAMES) == expected


def test_rename_requirement_without_renames_is_identity() -> None:
    dep = "anything; 'x' in variant_namespaces"
    assert rename_requirement(dep, frozendict()) == dep


def test_repack_variant_renames_package_and_dependencies(
    tmp_path: pathlib.Path,
) -> None:
    cfg = write_config(
        tmp_path,
        """
        [rename_config]
        nvidia-cudnn-cu12 = "nvidia-cudnn"
        nvidia-cublas-cu12 = "nvidia-cublas"

        [metadata_configs.default]
        normalize_package_name = false
        deps_add_list = ["extra-dep"]
        """,
    )
    dist_info = tmp_path / "nvidia_cudnn_cu12-9.1.0.dist-info"
    dist_info.mkdir()
    (dist_info / "METADATA").write_text(
        "Metadata-Version: 2.1\n"
        "Name: nvidia-cudnn-cu12\n"
        "Version: 9.1.0\n"
        "Requires-Dist: nvidia-cublas-cu12==12.9.1.4\n"
        "Requires-Dist: numpy\n"
    )

    repack_variant(
        metadata_config_name="default",
        variant_config_name=None,
        config_toml_filepath=cfg,
        metadata_f=dist_info / "METADATA",
    )

    new_dist_info = tmp_path / "nvidia_cudnn-9.1.0.dist-info"
    assert not dist_info.exists()
    metadata = email.parser.Parser().parsestr((new_dist_info / "METADATA").read_text())
    assert metadata["Name"] == "nvidia-cudnn"
    assert metadata.get_all("Requires-Dist") == [
        "extra-dep",
        "numpy",
        "nvidia-cublas==12.9.1.4",
    ]
