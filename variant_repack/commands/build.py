from __future__ import annotations

import argparse
import email.parser
import email.policy
import logging
import pathlib
import re
import tempfile
from typing import TYPE_CHECKING

from packaging.utils import canonicalize_name
from variantlib.api import make_variant_dist_info
from variantlib.constants import VALIDATION_WHEEL_NAME_REGEX
from variantlib.constants import VARIANT_DIST_INFO_FILENAME
from wheel._commands.pack import pack as wheel_pack
from wheel._commands.unpack import unpack as wheel_unpack

from variant_repack import __package_name__
from variant_repack.config import Config
from variant_repack.config import Metadata
from variant_repack.config import Profile

if TYPE_CHECKING:
    from collections.abc import Mapping
    from email.message import Message
    from typing import Any

    from variantlib.pyproject_toml import VariantPyProjectToml

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

METADATA_POLICY = email.policy.EmailPolicy(
    utf8=True,
    mangle_from_=False,
    refold_source="none",
)


def format_dict(
    input_dict: dict[str, Any], prefix: str = "\t", postfix: str = ""
) -> str:
    rslt_str = ""
    for key, _val in sorted(input_dict.items()):
        val = f"{_val:.1f}" if isinstance(_val, float) else _val
        tmp_str = f"{prefix}- {key}: {val}{postfix}"
        rslt_str += f"{tmp_str}\n"

    return rslt_str.rstrip()


def rename_package(
    metadata_f: pathlib.Path, metadata: Message[str, str], new_pkg_name: str
) -> pathlib.Path:
    # Rename the package name in the metadata
    old_pkg_name = metadata["Name"]
    logger.debug(f"Renaming package directory: {old_pkg_name} -> {new_pkg_name}")

    metadata.replace_header("Name", new_pkg_name)

    # Rename the .dist-info directory name
    dist_info_dir = metadata_f.parent

    _, pkg_version = dist_info_dir.name.split("-", maxsplit=1)

    new_dist_info_dir = dist_info_dir.with_name(
        f"{canonicalize_name(new_pkg_name).replace('-', '_')}-{pkg_version}"
    )
    dist_info_dir.rename(new_dist_info_dir)

    metadata_f = new_dist_info_dir / metadata_f.name

    logger.debug(f"Renamed dist-info directory: {dist_info_dir} -> {new_dist_info_dir}")

    return new_dist_info_dir


# The project name at the start of a PEP 508 string: `lib-smthg-else-cu12` in
# `lib-smthg-else-cu12[extra]>=12; platform_system == "Linux"`.
LEADING_REQUIREMENT_NAME_REGEX = re.compile(
    r"\s*(?P<name>[A-Z0-9](?:[A-Z0-9._-]*[A-Z0-9])?)", flags=re.IGNORECASE
)


def rename_requirement(dependency: str, renames: Mapping[str, str]) -> str:
    """Rename the project of a `Requires-Dist` value per `renames`.

    Only the leading project name is replaced; everything after it (extras, version
    specifiers, URL, markers) is kept byte for byte. The rest is deliberately not
    parsed: it may use variant markers (`"device" in variant_namespaces`) that
    `packaging` does not understand. A dependency whose name is not renamed is
    returned unchanged.
    """
    if (
        not renames
        or (match := LEADING_REQUIREMENT_NAME_REGEX.match(dependency)) is None
    ):
        return dependency

    if (new_name := renames.get(canonicalize_name(match["name"]))) is None:
        return dependency

    return (
        dependency[: match.start("name")] + new_name + dependency[match.end("name") :]
    )


def repack_variant(
    metadata_config: Metadata,
    renames: dict[str, str],
    metadata_f: pathlib.Path,
) -> pathlib.Path:
    # Input Validation
    if not metadata_f.exists() or not metadata_f.is_file():
        raise FileNotFoundError(f"METADATA file `{metadata_f}` does not exists.")

    with metadata_f.open(mode="rb") as fp:
        # Parse the metadata
        metadata_parser = email.parser.BytesParser()
        metadata = metadata_parser.parse(fp)

    # =========================== RENAMING PACKAGE NAME =========================== #

    dist_info_dir: pathlib.Path

    # Precedence: `rename_package_to` (this metadata config only), then the
    # file-wide `[rename_config]`, then `normalize_package_name`.
    new_pkg_name = metadata_config.replacement_name(metadata["Name"], renames)
    if new_pkg_name:
        dist_info_dir = rename_package(
            metadata_f=metadata_f, metadata=metadata, new_pkg_name=new_pkg_name
        )
    else:
        dist_info_dir = metadata_f.parent

    # ========================= CHECKING CONFIG TOML FILE ========================= #

    if metadata_config.normalize_version:
        metadata.replace_header("Version", metadata["Version"].split("+")[0])

    retained = [
        dep
        for dep in metadata.get_all("Requires-Dist", [])
        if not any(
            dep.startswith(prefix) for prefix in metadata_config.deps_remove_list
        )
    ]
    retained.extend(metadata_config.deps_add_list)
    output_dependencies = sorted(rename_requirement(dep, renames) for dep in retained)

    logger.debug(f"Total dependencies entries: {len(output_dependencies)}")
    for i, dep in enumerate(output_dependencies):
        logger.debug(f"  [{i + 1:02d}] {dep}")

    del metadata["Requires-Dist"]
    for dep in output_dependencies:
        metadata["Requires-Dist"] = dep

    with (dist_info_dir / metadata_f.name).open(mode="wb") as fp:
        fp.write(metadata.as_bytes(policy=METADATA_POLICY))
    return dist_info_dir


def make_variant(
    # Make Variant Parameters
    input_filepath: pathlib.Path,
    output_directory: pathlib.Path,
    variant_info: VariantPyProjectToml,
    # Variant Pack Parameters
    metadata: Metadata,
    profile: Profile,
    renames: dict[str, str],
) -> None:
    # Input Validation
    if not input_filepath.is_file():
        raise FileNotFoundError(f"Input Wheel File `{input_filepath}` does not exists.")

    # Input Validation - Wheel Filename is valid and non variant already.
    wheel_info = VALIDATION_WHEEL_NAME_REGEX.fullmatch(input_filepath.name)
    if wheel_info is None or wheel_info.group("variant_label") is not None:
        raise ValueError(f"{input_filepath.name!r} is not a valid wheel filename.")

    if not output_directory.is_dir():
        raise FileNotFoundError(
            f"Output Directory `{output_directory}` does not exists."
        )

    vdesc = profile.description()

    with tempfile.TemporaryDirectory(
        prefix=".variant-repack-", dir=output_directory
    ) as _tmpdir:
        tmpdir = pathlib.Path(_tmpdir)
        wheel_unpack(str(input_filepath), _tmpdir)

        unpacked_dir = next(tmpdir.iterdir())
        assert unpacked_dir.is_dir()

        distinfo_dir = None
        for _dir in unpacked_dir.iterdir():
            if _dir.is_dir() and _dir.name.endswith(".dist-info"):
                distinfo_dir = _dir
                break
        else:
            raise FileNotFoundError("No *.dist-info directory found in unpacked wheel")

        original_data_dir = distinfo_dir.with_suffix(".data")

        # Remove version suffix patterns like +cu126, +cpu, etc. from dist-info
        # directory name
        new_dir_name = re.sub(r"\+[a-zA-Z0-9_\.]+\.", ".", distinfo_dir.name)
        if metadata.normalize_version and new_dir_name != distinfo_dir.name:
            new_distinfo_dir = distinfo_dir.parent / new_dir_name
            distinfo_dir.rename(new_distinfo_dir)
            logger.debug(
                f"Renamed dist-info directory from {distinfo_dir.name} to "
                f"{new_dir_name}"
            )
            distinfo_dir = new_distinfo_dir

        # 1. Generate the `variants.json` file
        with (distinfo_dir / VARIANT_DIST_INFO_FILENAME).open(mode="wb") as fp:
            dist_info_data = make_variant_dist_info(
                vdesc,
                variant_info=variant_info,
            )
            fp.write(dist_info_data.encode("utf-8"))

        # 2. Edit the METADATA file
        final_distinfo_dir = repack_variant(
            metadata_config=metadata,
            renames=renames,
            metadata_f=distinfo_dir / "METADATA",
        )

        final_data_dir = final_distinfo_dir.with_suffix(".data")
        if original_data_dir != final_data_dir and original_data_dir.is_dir():
            original_data_dir.rename(final_data_dir)

        # 3. Repacking the wheel
        wheel_pack(str(unpacked_dir), _tmpdir, None)
        tmp_whl_filepath = next(tmpdir.glob("*.whl"))

        output_wheel_info = VALIDATION_WHEEL_NAME_REGEX.fullmatch(tmp_whl_filepath.name)
        if output_wheel_info is None:
            raise ValueError(
                f"{tmp_whl_filepath.name!r} is not a valid wheel filename."
            )

        # Determine output wheel filename
        output_filepath = (
            output_directory
            / f"{output_wheel_info.group('base_wheel_name')}-{vdesc.label}.whl"
        )
        tmp_whl_filepath.replace(output_filepath)

    logger.info("Variant Wheel Created: `%s`", output_filepath.resolve())


def build(args: list[str]) -> None:
    parser = argparse.ArgumentParser(
        prog=f"{__package_name__} build",
        description="Transform a normal Wheel into a Wheel Variant.",
    )

    parser.add_argument(
        "-i",
        "--input_file",
        dest="input_filepath",
        type=pathlib.Path,
        required=True,
        help="Wheel file to process",
    )

    parser.add_argument(
        "-o",
        "--output-directory",
        type=pathlib.Path,
        required=True,
        help="Output Directory to use to store the Wheel Variant",
    )

    parser.add_argument("--config", type=pathlib.Path, required=True)
    parser.add_argument(
        "--metadata-config-name",
        default=None,
        type=str,
        help="Metadata config name to be used from the `--config` file",
    )

    parser.add_argument(
        "--variant-config-name",
        type=str,
        help="Variant config name to be used from the `--config` file",
    )

    parser.add_argument(
        "--debug",
        default=False,
        action="store_true",
        help="Enable debug logging",
    )

    parsed_args = parser.parse_args(args)

    if parsed_args.debug:
        logger.setLevel(logging.DEBUG)

    logger.debug("\n==================== Parsed Arguments ====================")
    logger.debug(format_dict(vars(parsed_args)))
    logger.debug("==========================================================\n")

    try:
        config = Config.load(parsed_args.config)
        metadata = (
            config.metadata_configs[parsed_args.metadata_config_name]
            if parsed_args.metadata_config_name is not None
            else Metadata()
        )
        profile = (
            config.variant_configs[parsed_args.variant_config_name]
            if parsed_args.variant_config_name is not None
            else Profile()
        )
    except (KeyError, ValueError) as error:
        parser.error(f"{parsed_args.config}: {error}")

    make_variant(
        input_filepath=parsed_args.input_filepath,
        output_directory=parsed_args.output_directory,
        variant_info=config.variant_info(),
        metadata=metadata,
        profile=profile,
        renames=config.rename_config,
    )
