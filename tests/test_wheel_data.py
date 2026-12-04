from zipfile import ZipFile

import pytest
from wheel._commands.pack import pack

from variant_repack.commands.build import build


@pytest.mark.parametrize("rename", [True, False])
@pytest.mark.parametrize("normalize", [True, False])
def test_wheel_installation_data_follows_dist_info(tmp_path, rename, normalize):
    source = tmp_path / "source"
    old_stem = "example-1.0+local"
    dist_info = source / f"{old_stem}.dist-info"
    dist_info.mkdir(parents=True)
    (dist_info / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: example\nVersion: 1.0+local\n"
    )
    (dist_info / "WHEEL").write_text(
        "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n"
    )
    data = source / f"{old_stem}.data" / "headers"
    data.mkdir(parents=True)
    (data / "example.h").write_bytes(b"/* header */")
    pack(str(source), str(tmp_path), None)
    output = tmp_path / "output"
    output.mkdir()
    config = tmp_path / "config.toml"
    config.write_text(
        '[variant.default-priorities]\nnamespace=["ns"]\n'
        '[variant.providers.ns]\nrequires=["provider"]\n'
        "[metadata_configs.test]\n"
        + ("normalize_version=true\n" if normalize else "")
        + ('rename_package_to="renamed"\n' if rename else "")
    )
    build(
        [
            "-i",
            str(next(tmp_path.glob("*.whl"))),
            "-o",
            str(output),
            "--config",
            str(config),
            "--metadata-config-name",
            "test",
        ]
    )
    stem = ("renamed" if rename else "example") + (
        "-1.0" if normalize else "-1.0+local"
    )
    with ZipFile(next(output.glob("*.whl"))) as result:
        header = f"{stem}.data/headers/example.h"
        assert result.read(header) == b"/* header */"
        assert header.encode() in result.read(f"{stem}.dist-info/RECORD")
