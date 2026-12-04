from __future__ import annotations

import base64
import csv
import hashlib
import io
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import zipfile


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
