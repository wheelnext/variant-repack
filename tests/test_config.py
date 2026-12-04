import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from variant_repack.config import Config

token = st.from_regex(r"[a-z][a-z0-9_]{0,12}", fullmatch=True)


@st.composite
def documents(draw):
    ns, feature, value = draw(st.tuples(token, token, token))
    provider = draw(
        st.sampled_from(
            [
                {"requires": ["demo>=1; platform_system == 'Linux'"]},
                {"static-properties": {feature: [value]}},
                {"builtin": "abi_dependency"},
            ]
        )
    )
    if "builtin" in provider:
        ns = "abi_dependency"
    return {
        "variant": {
            "default-priorities": {"namespace": [ns]},
            "providers": {ns: provider},
        },
        "metadata_configs": {"default": {"normalize_version": draw(st.booleans())}},
        "variant_configs": {
            "test": {
                "properties": [{"namespace": ns, "feature": feature, "value": value}]
            }
        },
    }


@given(documents())
def test_valid_contract(doc):
    config = Config.model_validate(doc)
    assert (
        Config.model_validate(config.model_dump(by_alias=True, exclude_unset=True))
        == config
    )


@given(
    documents(),
    st.sampled_from(
        [
            "unknown",
            "boolean",
            "provider",
            "namespace",
            "requirement",
            "priority",
            "rename",
        ]
    ),
)
def test_invalid_contract(doc, mutation):
    ns = next(iter(doc["variant"]["providers"]))
    if mutation == "unknown":
        doc["variant_configs"]["test"]["lable"] = "misspelling"
    elif mutation == "boolean":
        doc["metadata_configs"]["default"]["normalize_version"] = "true"
    elif mutation == "provider":
        doc["variant"]["providers"][ns] = {"requires": ["pkg"], "static-properties": {}}
    elif mutation == "namespace":
        doc["variant_configs"]["test"]["properties"][0]["namespace"] = ns + "_other"
    elif mutation == "requirement":
        doc["metadata_configs"]["default"]["deps_add_list"] = ["pkg; variant_label =="]
    elif mutation == "priority":
        doc["variant"]["default-priorities"]["namespace"].append(ns)
    else:
        doc["rename_config"] = {"a": "b", "b": "c"}
    with pytest.raises(ValidationError):
        Config.model_validate(doc)


@given(documents(), token, st.lists(token, unique=True, min_size=1, max_size=5))
def test_order_namespaces_and_many_to_one_renames(doc, label, names):
    variant = doc["variant"]
    other = variant["default-priorities"]["namespace"][0] + "_second"
    variant["default-priorities"]["namespace"].append(other)
    variant["providers"][other] = {"requires": ["provider"], "optional": True}
    profile = doc["variant_configs"]["test"]
    profile["properties"].append(
        {"namespace": other, "feature": "mode", "value": "cpu"}
    )
    profile["variant_label"] = "v_" + label
    doc["variant_configs"]["cpu"] = {"properties": []}
    doc["metadata_configs"] = {name: {} for name in names}
    doc["rename_config"] = {
        name.replace("_", "x_") + "-source": "target" for name in names
    }
    config = Config.model_validate(doc)
    assert list(config.metadata_configs) == names
    assert list(config.variant.providers) == variant["default-priorities"]["namespace"]
    assert set(config.rename_config.values()) == {"target"}
    assert config.variant_configs["test"].description().label == "v_" + label
    assert config.variant_configs["cpu"].description().label == "null"


@pytest.mark.parametrize("field", ["deps_remove_list", "deps_add_list"])
@given(documents(), token)
def test_duplicate_entries_report_the_field(field, doc, name):
    doc["metadata_configs"]["default"][field] = [name, name]
    with pytest.raises(ValidationError) as error:
        Config.model_validate(doc)
    assert error.value.errors()[0]["loc"] == ("metadata_configs", "default", field)


def test_reload_and_reject_split_inputs(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text(
        '[variant.default-priorities]\nnamespace = ["device"]\n'
        '[variant.providers.device]\nrequires = ["driver"]\n'
    )
    Config.load(path)
    path.write_text("[metadata_configs.default]\n")
    with pytest.raises(ValueError, match="variant"):
        Config.load(path)


@given(
    features=st.dictionaries(
        token,
        st.lists(token, min_size=1, max_size=5, unique=True),
        min_size=1,
        max_size=4,
    )
)
def test_static_values_must_be_declared(features):
    first = next(iter(features))
    doc = {
        "variant": {
            "default-priorities": {"namespace": ["device"]},
            "providers": {
                "device": {
                    "static-properties": features,
                    "feature-order": list(features),
                }
            },
        },
        "variant_configs": {
            "gpu": {
                "properties": [
                    {"namespace": "device", "feature": first, "value": "0_missing"}
                ]
            }
        },
    }
    with pytest.raises(ValidationError, match="static value"):
        Config.model_validate(doc)


def test_standalone_build_provider_contract():
    doc = {
        "variant": {
            "default-priorities": {"namespace": ["device"]},
            "providers": {"device": {"build-requires": ["driver>=1"]}},
        },
    }
    config = Config.model_validate(doc)
    assert config.variant_info().providers["device"].build_requires == ["driver>=1"]
    with pytest.raises(ValueError, match="standalone"):
        config.validate_batch()
    doc["variant"]["providers"]["device"] = {
        "requires": ["driver; variant_label == 'gpu'"]
    }
    with pytest.raises(ValidationError, match="requires"):
        Config.model_validate(doc)
