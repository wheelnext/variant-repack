# Fake torch project

This project supplies a small, realistic wheel for testing `variant-repack`.
It contains a stub `torch` module and uses the package name, version, and
dependency declarations from the upstream torch 2.15.0 metadata. The module
contains no tensor operations, GPU code, or other PyTorch functionality.

The project uses Flit to build `torch-2.15.0-py3-none-any.whl`. That wheel is
stored in `tests/artifacts/` and reused as the input for every scenario in
`tests/test_repack_torch.py`. Tests use the prebuilt wheel without building
or installing this project.

The tests repack the wheel into temporary directories using minimal provider and
mutation configurations defined directly in each test. Those configurations
are written to TOML files in temporary directories; each test varies one setting. They
check dependency renaming, additions and removals, package renaming, variant
labels and properties, and preservation of metadata and package files. They
also verify that the repacked wheel's RECORD hashes and sizes are valid and
that the shared input wheel remains unchanged.

`upstream-metadata.txt` records the original metadata used to populate
`pyproject.toml`. It lets the tests verify that the fake project's dependency
requirements match the upstream package, including extras and environment
markers. This README becomes the description body in the built wheel's
METADATA, allowing the tests to check that repacking preserves it.

To rebuild the shared wheel, run these commands from the `variant-repack` root:

```sh
FLIT_NO_NETWORK=1 uv run flit -f tests/artifacts/packages/torch/pyproject.toml build --format wheel
mv tests/artifacts/packages/torch/dist/torch-2.15.0-py3-none-any.whl tests/artifacts/
```
