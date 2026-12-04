"""Shared input contract for single-wheel and batch builds."""

from __future__ import annotations

import json
import re
import tomllib
from typing import TYPE_CHECKING
from typing import Annotated
from typing import Literal
from typing import Self

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name
from pydantic import AfterValidator
from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from pydantic import model_validator
from variantlib.models.variant import VariantDescription
from variantlib.models.variant import VariantProperty
from variantlib.pyproject_toml import VariantPyProjectToml

if TYPE_CHECKING:
    from pathlib import Path

Name = Annotated[str, Field(pattern=r"^[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?$")]
Token = Annotated[str, Field(pattern=r"^[a-z0-9_]+$")]
Value = Annotated[str, Field(pattern=r"^[a-z0-9_.]+$")]
Text = Annotated[str, Field(min_length=1)]


def unique(items: list) -> list:
    if len(items) != len(set(items)):
        raise ValueError("entries must be unique")
    return items


def dependency_requirement(value: str) -> str:
    try:
        Requirement(value)
    except ValueError:
        # Validate extended marker grammar using standard marker identifiers.
        # Preserve quoted literals and the original requirement written to METADATA.
        prefix, sep, marker = value.partition(";")
        marker = re.sub(
            r"""('[^']*'|"[^"]*")|\bvariant_(?:label|namespaces|features|properties)\b""",
            lambda match: match[1] or "extra",
            marker,
        )
        Requirement(prefix + sep + marker)
    return value


def provider_requirement(value: str) -> str:
    Requirement(value)
    return value


RequirementText = Annotated[str, AfterValidator(dependency_requirement)]
ProviderRequirements = Annotated[
    list[Annotated[str, AfterValidator(provider_requirement)]],
    Field(min_length=1, json_schema_extra={"uniqueItems": True}),
    AfterValidator(unique),
]
Distinct = Field(json_schema_extra={"uniqueItems": True})


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Priorities(Model):
    namespace: Annotated[
        list[Token], Field(min_length=1), Distinct, AfterValidator(unique)
    ]


class Provider(Model):
    optional: bool = False


class PluginProvider(Provider):
    plugin_api: str | None = Field(
        default=None,
        alias="plugin-api",
        pattern=r"^[A-Za-z0-9_.]+(?: *: *[A-Za-z0-9_.]+)?$",
    )


class Plugin(PluginProvider):
    requires: ProviderRequirements


class BuildPlugin(PluginProvider):
    """Standalone builds resolve this provider when expanding wheel metadata."""

    build_requires: ProviderRequirements = Field(alias="build-requires")


class Static(Provider):
    static_properties: dict[
        Token,
        Annotated[list[Value], Field(min_length=1), Distinct, AfterValidator(unique)],
    ] = Field(alias="static-properties", min_length=1)
    feature_order: (
        Annotated[list[Token], Field(min_length=1), Distinct, AfterValidator(unique)]
        | None
    ) = Field(default=None, alias="feature-order")


class Builtin(Provider):
    builtin: Literal["abi_dependency"]


class Variant(Model):
    priorities: Priorities = Field(alias="default-priorities")
    providers: dict[Token, Plugin | BuildPlugin | Static | Builtin]


class Metadata(Model):
    """Package and dependency rewrites for the selected profile."""

    normalize_package_name: bool = False
    normalize_version: bool = False
    rename_package_to: Name | None = None
    deps_remove_list: Annotated[list[Text], Distinct, AfterValidator(unique)] = Field(
        default_factory=list
    )
    deps_add_list: Annotated[
        list[RequirementText], Distinct, AfterValidator(unique)
    ] = Field(default_factory=list)

    def replacement_name(self, name: str, renames: dict[str, str]) -> str | None:
        canonical = canonicalize_name(name)
        if replacement := self.rename_package_to or renames.get(canonical):
            return replacement
        if not self.normalize_package_name:
            return None
        prefix, _, suffix = canonical.rpartition("-")
        if prefix and suffix in {
            "cpu",
            "cu11",
            "cu12",
            "cu13",
            "cu118",
            "cu126",
            "cu128",
            "cu129",
            "cuda11x",
            "cuda12x",
            "cuda13x",
        }:
            return prefix
        return canonical


class Property(Model):
    namespace: Token
    feature: Token
    value: Value


class Profile(Model):
    """Wheel properties and the optional explicit output label."""

    variant_label: Value | None = None
    properties: list[Property] = Field(default_factory=list)

    def description(self) -> VariantDescription:
        return VariantDescription(
            properties=[VariantProperty(**p.model_dump()) for p in self.properties],
            label=self.variant_label,
        )


class Config(Model):
    """Provider declarations and named wheel transformation profiles."""

    variant: Variant
    metadata_configs: dict[str, Metadata] = Field(default_factory=dict)
    variant_configs: dict[str, Profile] = Field(default_factory=dict)
    rename_config: dict[Name, Name] = Field(default_factory=dict)

    def variant_info(self) -> VariantPyProjectToml:
        return VariantPyProjectToml(
            {"variant": self.variant.model_dump(by_alias=True, exclude_unset=True)}
        )

    @model_validator(mode="after")
    def validate_relationships(self) -> Self:
        renames = {}
        for old, new in self.rename_config.items():
            key = canonicalize_name(old)
            if key == canonicalize_name(new):
                raise ValueError(f"rename_config: {old!r} is renamed to itself")
            if key in renames:
                raise ValueError(f"rename_config: {old!r} is listed twice")
            renames[key] = new
        for old, new in renames.items():
            if canonicalize_name(new) in renames:
                raise ValueError(
                    f"rename_config: map {old!r} directly to the final name"
                )
        self.rename_config = renames
        self.variant_info()
        for name, profile in self.variant_configs.items():
            for prop in profile.properties:
                if prop.namespace not in self.variant.providers:
                    raise ValueError(
                        f"variant_configs.{name}: unknown namespace {prop.namespace!r}"
                    )
                provider = self.variant.providers[prop.namespace]
                if isinstance(
                    provider, Static
                ) and prop.value not in provider.static_properties.get(
                    prop.feature, []
                ):
                    raise ValueError(
                        f"variant_configs.{name}: {prop.namespace}.{prop.feature} "
                        f"does not declare static value {prop.value!r}"
                    )
            try:
                profile.description()
            except ValueError as error:
                raise ValueError(f"variant_configs.{name}: {error}") from error
        return self

    def validate_batch(self) -> None:
        for namespace, provider in self.variant.providers.items():
            if isinstance(provider, BuildPlugin):
                raise ValueError(  # noqa: TRY004 - batch support is a configuration constraint
                    f"variant.providers.{namespace}.build-requires is only "
                    "supported by standalone builds"
                )
        if "default" not in self.metadata_configs or not self.variant_configs:
            raise ValueError(
                "batch builds require metadata_configs.default and variant_configs"
            )
        for name, profile in self.variant_configs.items():
            if not profile.variant_label or not profile.properties:
                raise ValueError(
                    f"variant_configs.{name}: batch builds require "
                    "variant_label and properties"
                )

    @classmethod
    def load(cls, path: Path, *, batch: bool = False) -> Self:
        try:
            with path.open("rb") as stream:
                config = cls.model_validate(tomllib.load(stream))
            if batch:
                config.validate_batch()
        except (ValueError, OSError) as error:
            raise ValueError(f"{path}: {error}") from error
        return config


def input_schema() -> dict:
    """Generate the standalone TOML input schema for editors and CI."""
    schema = Config.model_json_schema(by_alias=True)

    def close_pattern_maps(node: dict) -> None:
        if "patternProperties" in node:
            node["additionalProperties"] = False
        for value in node.values():
            if isinstance(value, dict):
                close_pattern_maps(value)
            elif isinstance(value, list):
                for item in value:
                    if isinstance(item, dict):
                        close_pattern_maps(item)

    close_pattern_maps(schema)
    return {"$schema": "https://json-schema.org/draft/2020-12/schema", **schema}


if __name__ == "__main__":
    print(json.dumps(input_schema(), indent=2))  # noqa: T201
