# Offline wheel fixtures

Both wheels are built with Flit from the projects under `packages/`.
The tests use the checked-in wheels and verify their metadata and RECORD hashes.

- `torch` exercises dependency markers, extras, and individual repack settings.
- `libwhatever-cu12` exercises a distribution rename to `libwhatever` and a
  dependency rename from `lib-smthg-else-cu12==12.1.2` to `lib-smthg-else==12.1.2`
  in one `cuda12` variant wheel.

To reproduce both wheels from the repository root:

```sh
for fixture in tests/artifacts/packages/{torch,libwhatever-cu12}; do
    SOURCE_DATE_EPOCH=1704067200 FLIT_NO_NETWORK=1 uv run --locked flit -f "$fixture/pyproject.toml" build --format wheel
    mv "$fixture"/dist/*.whl tests/artifacts/
done
```
