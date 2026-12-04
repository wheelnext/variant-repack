from __future__ import annotations

import email.parser
import textwrap
from typing import TYPE_CHECKING

import pytest
from frozendict import frozendict

from variant_repack.commands.build import rename_requirement
from variant_repack.commands.build import repack_variant
from variant_repack.config import Config

if TYPE_CHECKING:
    import pathlib


def write_config(tmp_path: pathlib.Path, body: str) -> pathlib.Path:
    cfg = tmp_path / "config.toml"
    cfg.write_text(
        '[variant.default-priorities]\nnamespace=["ns"]\n[variant.providers.ns]\nrequires=["demo"]\n'
        + textwrap.dedent(body)
    )
    return cfg


def test_read_rename_config_canonicalizes_keys(tmp_path: pathlib.Path) -> None:
    cfg = write_config(
        tmp_path,
        """
        [rename_config]
        "Lib_Smthg_Else.cu12" = "lib-smthg-else"
        lib-link-cu12 = "lib-link"
        """,
    )
    assert Config.load(cfg).rename_config == {
        "lib-smthg-else-cu12": "lib-smthg-else",
        "lib-link-cu12": "lib-link",
    }


def test_read_rename_config_is_optional(tmp_path: pathlib.Path) -> None:
    cfg = write_config(tmp_path, "[metadata_configs.default]\n")
    assert Config.load(cfg).rename_config == {}


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ('a = "a"', "renamed to itself"),
        ('A_b = "x"\na-B = "y"', "listed twice"),
        ('a = "b"\nb = "c"', "map 'a' directly"),
        ('a = "not a name"', "rename_config"),
        ("a = 1", "rename_config"),
        ('zope.interface = "x"', "rename_config"),
    ],
)
def test_read_rename_config_rejects(
    tmp_path: pathlib.Path, body: str, message: str
) -> None:
    cfg = write_config(tmp_path, f"[rename_config]\n{body}\n")
    with pytest.raises(ValueError, match=message):
        Config.load(cfg)


RENAMES = frozendict({"lib-smthg-else-cu12": "lib-smthg-else"})


@pytest.mark.parametrize(
    ("dependency", "expected"),
    [
        ("lib-smthg-else-cu12", "lib-smthg-else"),
        ("LIB_SMTHG_ELSE_CU12==12.9.1.4", "lib-smthg-else==12.9.1.4"),
        # everything after the name is kept byte for byte
        (
            "lib-smthg-else-cu12[extra]<13,>=12; platform_system == 'Linux'",
            "lib-smthg-else[extra]<13,>=12; platform_system == 'Linux'",
        ),
        ("lib-smthg-else-cu12 (>=12)", "lib-smthg-else (>=12)"),
        ("lib-smthg-else-cu12 @ https://x/y.whl", "lib-smthg-else @ https://x/y.whl"),
        # variant markers, which `packaging` cannot parse
        (
            "lib-smthg-else-cu12==12.9; 'device' in variant_namespaces",
            "lib-smthg-else==12.9; 'device' in variant_namespaces",
        ),
        # not renamed: returned byte for byte, even a prefix match
        (
            "lib-smthg-else-cu12x>=1;  python_version>'3'",
            "lib-smthg-else-cu12x>=1;  python_version>'3'",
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
        libwhatever-cu12 = "libwhatever"
        lib-smthg-else-cu12 = "lib-smthg-else"

        [metadata_configs.default]
        normalize_package_name = false
        deps_add_list = ["extra-dep"]
        """,
    )
    dist_info = tmp_path / "libwhatever_cu12-9.1.0.dist-info"
    dist_info.mkdir()
    (dist_info / "METADATA").write_text(
        "Metadata-Version: 2.1\n"
        "Name: libwhatever-cu12\n"
        "Version: 9.1.0\n"
        "Requires-Dist: lib-smthg-else-cu12==12.9.1.4\n"
        "Requires-Dist: numpy\n"
    )

    config = Config.load(cfg)
    repack_variant(
        metadata_config=config.metadata_configs["default"],
        renames=config.rename_config,
        metadata_f=dist_info / "METADATA",
    )

    new_dist_info = tmp_path / "libwhatever-9.1.0.dist-info"
    assert not dist_info.exists()
    metadata = email.parser.Parser().parsestr((new_dist_info / "METADATA").read_text())
    assert metadata["Name"] == "libwhatever"
    assert metadata.get_all("Requires-Dist") == [
        "extra-dep",
        "lib-smthg-else==12.9.1.4",
        "numpy",
    ]
