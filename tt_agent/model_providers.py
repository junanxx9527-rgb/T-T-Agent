from __future__ import annotations

import urllib.parse
from dataclasses import asdict, dataclass
from typing import Any


OPENAI_RESPONSES_ENDPOINT = "https://api.openai.com/v1/responses"


@dataclass(frozen=True, slots=True)
class ModelProviderProfile:
    """Provider-level contract; model-specific capabilities remain unproven."""

    id: str
    label: str
    aliases: tuple[str, ...]
    protocol: str
    endpoint_policy: str
    credential_environment: str
    default_endpoint: str | None
    required_contract: tuple[str, ...]
    optional_capabilities: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["aliases"] = list(self.aliases)
        payload["required_contract"] = list(self.required_contract)
        payload["optional_capabilities"] = list(self.optional_capabilities)
        return payload


_COMMON_REQUIRED_CONTRACT = (
    "responses_api_shape",
    "text_input",
    "strict_json_schema_output",
)
_MODEL_DEPENDENT_CAPABILITIES = (
    "file_input",
    "function_tools",
    "image_input",
    "long_context",
    "streaming",
)

MODEL_PROVIDER_PROFILES = {
    "openai": ModelProviderProfile(
        id="openai",
        label="OpenAI Responses API",
        aliases=(),
        protocol="responses",
        endpoint_policy="fixed_official_https",
        credential_environment="OPENAI_API_KEY",
        default_endpoint=OPENAI_RESPONSES_ENDPOINT,
        required_contract=_COMMON_REQUIRED_CONTRACT,
        optional_capabilities=_MODEL_DEPENDENT_CAPABILITIES,
    ),
    "responses-compatible": ModelProviderProfile(
        id="responses-compatible",
        label="Responses-compatible API",
        aliases=("compatible",),
        protocol="responses-compatible",
        endpoint_policy="configured_https_or_local_http",
        credential_environment="COMPATIBLE_API_KEY",
        default_endpoint=None,
        required_contract=_COMMON_REQUIRED_CONTRACT,
        optional_capabilities=_MODEL_DEPENDENT_CAPABILITIES,
    ),
}


def normalize_provider(provider: str) -> str:
    cleaned = str(provider).strip().casefold()
    for profile in MODEL_PROVIDER_PROFILES.values():
        if cleaned == profile.id or cleaned in profile.aliases:
            return profile.id
    raise ValueError(f"Unsupported model provider: {provider}")


def get_provider_profile(provider: str) -> ModelProviderProfile:
    return MODEL_PROVIDER_PROFILES[normalize_provider(provider)]


def list_provider_profiles() -> list[dict[str, Any]]:
    return [
        MODEL_PROVIDER_PROFILES[key].to_dict()
        for key in sorted(MODEL_PROVIDER_PROFILES)
    ]


def resolve_responses_endpoint(provider: str, endpoint: str | None) -> str:
    profile = get_provider_profile(provider)
    if profile.id == "openai":
        if endpoint and endpoint.strip() != profile.default_endpoint:
            raise ValueError(
                "The OpenAI provider uses the fixed official Responses endpoint"
            )
        assert profile.default_endpoint is not None
        return profile.default_endpoint

    if not endpoint or not endpoint.strip():
        raise ValueError("A Responses-compatible provider requires an endpoint")
    cleaned = endpoint.strip()
    parsed = urllib.parse.urlparse(cleaned)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Endpoint must be an HTTP(S) URL")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("Model endpoint credentials must not be embedded in the URL")
    if parsed.scheme == "http" and parsed.hostname not in {
        "localhost",
        "127.0.0.1",
        "::1",
    }:
        raise ValueError(
            "Plain HTTP is allowed only on localhost for a local model endpoint"
        )
    return cleaned


def resolve_credential_environment(
    provider: str, requested: str | None = None
) -> str:
    profile = get_provider_profile(provider)
    if requested is None or not requested.strip():
        return profile.credential_environment
    cleaned = requested.strip()
    if profile.id != "openai" and cleaned.casefold() == "openai_api_key".casefold():
        raise ValueError(
            "OPENAI_API_KEY cannot be used with a non-OpenAI model provider"
        )
    return cleaned
