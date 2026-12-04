# CLI and wheel-repacking tests

`test_repack_torch.py` exercises metadata and variant configuration through the
real `variant_repack` command dispatcher. Each test writes the minimal TOML it
needs into its temporary directory. No repacking configuration is vendored.
`test_cli.py` covers command dispatch, command-line spellings, help, version,
metadata dumping, index generation, and usage errors.

## Shared input and common assertions

The PyTorch scenarios read the prebuilt
`artifacts/torch-2.15.0-py3-none-any.whl`, built with Flit from
`artifacts/packages/torch/`. Tests never rebuild it. Repacking outputs go to
pytest temporary directories.

`test_repack_libwhatever.py` uses the synthetic libwhatever-cu12 fixture. It checks the
project requirements, renames the distribution and its pinned dependency in a single build, validates
the resulting core and variant metadata, and verifies every RECORD entry.

Every successful PyTorch repack checks the exact output filename, package name, version,
complete dependency list, description body, all unrelated metadata headers,
module contents, wheel tags, and RECORD hashes/sizes. The input wheel must remain
byte-for-byte unchanged. Network connections are blocked in the repacking tests.

## TOML features and expected results

Each row names a separate test or parameterized test. Other mutation settings
are omitted, so a dependency removal cannot accidentally pass because a rename
or addition happened in the same test.

| Feature | Test | Expected result |
| --- | --- | --- |
| No selected metadata/variant config | `test_repack_without_selected_configs` | Identity and requirements preserved; null variant emitted. |
| `normalize_package_name` | `test_normalization_preserves_plain_torch`, `test_normalization_strips_suffix_in_isolation` | Plain torch unchanged; enabled strips the tested CUDA/CPU suffix; disabled preserves it. |
| `normalize_version` | Same normalization tests | Plain version unchanged; enabled removes `+cu13`; disabled preserves it. |
| `rename_package_to` | `test_rename_package_to` | Name, dist-info directory and wheel filename change; dependencies do not. |
| `rename_config`: package identity | `test_rename_config_package` | The mapped package name is used consistently throughout the wheel. |
| `rename_config`: requirement identity | `test_rename_config_dependency` | Each CUDA dependency is tested separately; only its name changes, preserving version pins and markers. |
| `deps_remove_list` | `test_deps_remove_list` | Prefix-matching dependencies disappear; all others remain. |
| `deps_add_list` | `test_deps_add_list` | The added requirement retains its extras, version constraint and marker verbatim. |
| `variant_label` | `test_variant_label` | Selected label appears in filename and variant JSON. |
| `properties` namespace/feature/value | `test_variant_properties` | The configured triple appears in JSON and produces the expected generated hash label. |
| Provider `requires` | `test_provider_requires` | Requirement and platform marker appear verbatim in variant JSON. |
| Provider `plugin-api` | `test_provider_plugin_api` | The specified plugin object appears in variant JSON. |
| `default-priorities.namespace` | `test_namespace_priority` | The configured namespace preference appears in variant JSON. |

The ordering tests remove a dependency by its original name and replace it with
a pinned requirement using that same name. The final rename preserves the new
requirement’s extras, version pin, and marker.

The library requires namespace priorities and a provider declaration for these
variants. Those are fixed prerequisites. A non-null custom label also requires a
property; label tests hold that property constant while varying only the label.
Property tests omit the label to check automatic generation.

Positive normalization tests extract METADATA from the shared wheel and change
only the relevant identity header before calling `repack_variant`. This verifies
actual stripping without building another input wheel. Full wheel tests verify
that enabling either flag preserves an already-normalized input.

## CLI options and expected results

| Command/options | Tests and expected result |
| --- | --- |
| `-v`, `--version` | `test_cli_version`: installed executable prints the package version and exits zero. |
| `-h`, `--help` | `test_cli_help`: top-level and all three commands display usage and exit zero. |
| `build -i`, `--input_file` | `test_cli_input_option`: each spelling reads the shared wheel successfully. |
| `build -o`, `--output-directory` | `test_cli_output_option`: each spelling writes exactly one verified output wheel to the chosen directory. |
| `build --config` | Each repack reads a unified provider and profile configuration. `test_cli_relative_config` verifies working-directory resolution. |
| `build --metadata-config-name` | `test_cli_metadata_config_selection`: only the selected metadata table applies. |
| `build --variant-config-name` | `test_cli_variant_config_selection`: only the selected variant table applies. |
| Unknown config selections | `test_cli_unknown_config_selection`: each selector reports a CLI usage error. |
| `build --debug` | `test_cli_debug`: build logger becomes DEBUG and output contents remain correct; ordinary repacks verify INFO. |
| `dump-metadata -f`, `--file` | `test_dump_file`: each spelling prints the full METADATA verbatim. |
| `dump-metadata -d`, `--directory` | `test_dump_directory`: each spelling prints the wheel heading and full METADATA. |
| `dump-metadata --only-deps` | `test_dump_only_deps`: prints exactly the Requires-Dist lines. |
| `create-project-index -d`, `--directory` | `test_index_directory`: each spelling writes an index containing the wheel filename and correct SHA-256. |
| Missing/invalid CLI arguments | `test_cli_usage_errors`: missing command, unknown command, missing required arguments and conflicting dump inputs exit two. |

These tests cover the repacker's supported mutation keys and the provider fields
used by this project. They do not claim exhaustive coverage of the external
variantlib library's entire TOML schema or every possible invalid input.

Run from the variant-repack root:

```sh
uv run --locked --extra test pytest
```
