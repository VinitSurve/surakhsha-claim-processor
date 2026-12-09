"""Provider-specific JSON schema preparation and authoritative Draft 2020-12 validation."""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass
from typing import Any, Iterable

import jsonschema

from suraksha_claim_processor.llm.providers.errors import (
    AdapterCallError,
    ProviderErrorCategory,
)

# Keywords documented in google-genai Types.GenerateContentConfig.response_json_schema as unenforced/unsupported
GEMINI_UNSUPPORTED_KEYWORDS: frozenset[str] = frozenset(
    {
        "$schema",
        "minLength",
        "maxLength",
        "pattern",
        "minProperties",
        "maxProperties",
        "uniqueItems",
    }
)

# Validation keywords stripped for Groq constrained decoding (`strict: true`), while enforced locally
GROQ_STRICT_UNSUPPORTED_KEYWORDS: frozenset[str] = frozenset(
    {
        "$schema",
        "minLength",
        "maxLength",
        "minItems",
        "maxItems",
        "minimum",
        "maximum",
        "exclusiveMinimum",
        "exclusiveMaximum",
        "pattern",
        "minProperties",
        "maxProperties",
        "uniqueItems",
        "format",
    }
)


@dataclass(frozen=True)
class PreparedProviderSchema:
    """Describes the wire schema sent to a provider without mutating the authoritative schema."""

    provider: str
    wire_schema: dict[str, Any]
    stripped_keywords: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()


def _strip_unsupported_keywords(
    node: Any,
    unsupported: frozenset[str],
    stripped_found: set[str],
) -> Any:
    if isinstance(node, dict):
        cleaned: dict[str, Any] = {}
        for key, value in node.items():
            if key in unsupported:
                stripped_found.add(key)
                continue
            cleaned[key] = _strip_unsupported_keywords(value, unsupported, stripped_found)
        return cleaned
    if isinstance(node, list):
        return [_strip_unsupported_keywords(item, unsupported, stripped_found) for item in node]
    return node


def _validate_groq_strict_structure(node: Any, path: str = "<root>") -> None:
    if not isinstance(node, dict):
        return
    node_type = node.get("type")
    if node_type == "object" or (isinstance(node_type, list) and "object" in node_type):
        if node.get("additionalProperties") is not False:
            raise AdapterCallError(
                ProviderErrorCategory.INVALID_REQUEST,
                f"Groq strict schema requires additionalProperties=False at {path}.",
            )
        props = node.get("properties")
        if isinstance(props, dict):
            required = set(node.get("required") or [])
            missing_req = sorted(set(props.keys()) - required)
            if missing_req:
                raise AdapterCallError(
                    ProviderErrorCategory.INVALID_REQUEST,
                    f"Groq strict schema requires all properties in 'required' at {path}: missing {missing_req}.",
                )
            for prop_name, sub in props.items():
                _validate_groq_strict_structure(sub, f"{path}.{prop_name}")
    if "items" in node:
        _validate_groq_strict_structure(node["items"], f"{path}[]")
    for union_key in ("anyOf", "oneOf", "allOf"):
        branches = node.get(union_key)
        if isinstance(branches, list):
            for idx, branch in enumerate(branches):
                _validate_groq_strict_structure(branch, f"{path}.{union_key}[{idx}]")


def prepare_gemini_json_schema(original_schema: dict[str, Any]) -> PreparedProviderSchema:
    """Prepare a wire-safe JSON schema copy for Gemini ``response_json_schema``."""
    if not isinstance(original_schema, dict):
        raise AdapterCallError(ProviderErrorCategory.INVALID_REQUEST, "Schema must be a JSON Schema dictionary.")
    stripped: set[str] = set()
    wire = _strip_unsupported_keywords(copy.deepcopy(original_schema), GEMINI_UNSUPPORTED_KEYWORDS, stripped)
    notes: list[str] = []
    if stripped:
        notes.append(
            "Stripped Gemini-unenforced keywords from wire schema (enforced locally post-parse): "
            + ", ".join(sorted(stripped))
        )
    return PreparedProviderSchema(
        provider="gemini",
        wire_schema=wire,
        stripped_keywords=tuple(sorted(stripped)),
        notes=tuple(notes),
    )


def prepare_groq_json_schema(
    original_schema: dict[str, Any],
    *,
    strict: bool = True,
) -> PreparedProviderSchema:
    """Prepare a wire-safe JSON schema copy for Groq ``response_format``."""
    if not isinstance(original_schema, dict):
        raise AdapterCallError(ProviderErrorCategory.INVALID_REQUEST, "Schema must be a JSON Schema dictionary.")
    copied = copy.deepcopy(original_schema)
    if strict:
        _validate_groq_strict_structure(copied)
        unsupported = GROQ_STRICT_UNSUPPORTED_KEYWORDS
    else:
        unsupported = frozenset({"$schema"})
    stripped: set[str] = set()
    wire = _strip_unsupported_keywords(copied, unsupported, stripped)
    notes: list[str] = []
    if stripped:
        notes.append(
            f"Stripped Groq (strict={strict}) unsupported constraint keywords from wire schema "
            "(enforced locally post-parse): " + ", ".join(sorted(stripped))
        )
    return PreparedProviderSchema(
        provider="groq",
        wire_schema=wire,
        stripped_keywords=tuple(sorted(stripped)),
        notes=tuple(notes),
    )


def _strip_optional_markdown_fences(raw_text: str) -> str:
    clean = raw_text.strip()
    if clean.startswith("```"):
        lines = clean.splitlines()
        if len(lines) >= 3 and lines[-1].strip().startswith("```"):
            return "\n".join(lines[1:-1]).strip()
    return clean


def parse_and_validate_json(
    raw_text: str | None,
    *,
    schema: dict[str, Any],
    provider: str,
    extra_secrets: Iterable[str] = (),
) -> dict[str, Any]:
    """Parse JSON strictly (without repair) and validate against authoritative Draft 2020-12 schema."""
    if not isinstance(raw_text, str) or not raw_text.strip():
        raise AdapterCallError(
            ProviderErrorCategory.INVALID_JSON,
            f"{provider} returned empty response content.",
            extra_secrets=extra_secrets,
        )

    clean = _strip_optional_markdown_fences(raw_text)
    try:
        loaded = json.loads(clean)
    except json.JSONDecodeError as exc:
        raise AdapterCallError(
            ProviderErrorCategory.INVALID_JSON,
            f"{provider} returned malformed JSON: {exc}",
            extra_secrets=extra_secrets,
        ) from None

    if not isinstance(loaded, dict):
        raise AdapterCallError(
            ProviderErrorCategory.SCHEMA_VALIDATION_ERROR,
            f"{provider} JSON output must be an object, got {type(loaded).__name__}.",
            extra_secrets=extra_secrets,
        )

    validator = jsonschema.Draft202012Validator(schema)
    errors = list(validator.iter_errors(loaded))
    if errors:
        first = errors[0]
        path = ".".join(str(p) for p in first.path) or "<root>"
        raise AdapterCallError(
            ProviderErrorCategory.SCHEMA_VALIDATION_ERROR,
            f"Original Draft 2020-12 schema validation failed at {path}: {first.message}",
            extra_secrets=extra_secrets,
        )
    return loaded
