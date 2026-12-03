# Fake torch project and shared wheel

`packages/torch/` is a real, minimal Python project with a `pyproject.toml`,
Flit's `flit_core.buildapi` backend, a README, and a stub `torch` module.
Its name, version, dependencies (including optional extras), description, and
other project metadata come from the upstream torch metadata linked below.
Flit generates the wheel metadata and RECORD; no archive contents are patched.
The fixture is pure Python, so its wheel tag is `py3-none-any`.

`torch-2.15.0-py3-none-any.whl` is the prebuilt artifact used by every scenario in
`test_repack_torch.py`. Tests never build or modify an input wheel. They vary only
the repacking configuration and write their output wheels to temporary directories.
The plain torch name and version let normalization cases verify preservation;
they do not exercise stripping CUDA suffixes or local version identifiers.

To deliberately rebuild the shared artifact, from the variant-repack root:

```sh
FLIT_NO_NETWORK=1 uv run flit -f tests/artifacts/packages/torch/pyproject.toml build --format wheel
mv tests/artifacts/packages/torch/dist/torch-2.15.0-py3-none-any.whl tests/artifacts/
```

`packages/torch/upstream-metadata.txt` preserves the original input from:
https://files.pythonhosted.org/packages/7f/a8/dec4f9c0e4c1c9403294a62d5647fc5e46d23348bbd25f8ff143e57364cd/torch-2.15.0-cp315-cp315t-manylinux_2_28_x86_64.whl.metadata

SHA-256: `d62a4b24197d91c72e2ced62213f5dd9356f008e8c454f969c70ac11cb82417e`

Flit generates its own metadata version and formatting. The original binary
wheel's License-File headers are omitted because this project has no vendored
binary libraries or their license files. Tests check dependency equivalence to
the upstream snapshot as well as preservation through repacking.

The tests define minimal provider and mutation configurations inline and write
TOML only into their temporary directories. No repacking configs are vendored.
Each setting has its own test; unrelated mutation settings are left unset.
Positive suffix-normalization checks use metadata extracted from the shared
wheel, with only the relevant identity header changed. They build no new wheel.
