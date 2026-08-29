from __future__ import annotations

import unittest

from tt_agent.cli import build_parser
from tt_agent.model_providers import (
    OPENAI_RESPONSES_ENDPOINT,
    get_provider_profile,
    list_provider_profiles,
    normalize_provider,
    resolve_credential_environment,
    resolve_responses_endpoint,
)


class ModelProviderContractTests(unittest.TestCase):
    def test_provider_alias_and_profiles_share_one_contract(self) -> None:
        self.assertEqual("responses-compatible", normalize_provider("compatible"))
        profiles = {item["id"]: item for item in list_provider_profiles()}
        self.assertEqual({"openai", "responses-compatible"}, set(profiles))
        self.assertEqual(
            "COMPATIBLE_API_KEY",
            profiles["responses-compatible"]["credential_environment"],
        )
        self.assertIn(
            "strict_json_schema_output",
            profiles["openai"]["required_contract"],
        )
        self.assertEqual(
            "responses-compatible", get_provider_profile("compatible").id
        )

    def test_endpoint_policy_keeps_openai_fixed_and_plain_http_local(self) -> None:
        self.assertEqual(
            OPENAI_RESPONSES_ENDPOINT,
            resolve_responses_endpoint("openai", None),
        )
        with self.assertRaises(ValueError):
            resolve_responses_endpoint(
                "openai", "https://example.com/v1/responses"
            )
        self.assertEqual(
            "http://127.0.0.1:8000/v1/responses",
            resolve_responses_endpoint(
                "responses-compatible",
                "http://127.0.0.1:8000/v1/responses",
            ),
        )
        with self.assertRaises(ValueError):
            resolve_responses_endpoint(
                "responses-compatible", "http://example.com/v1/responses"
            )
        with self.assertRaises(ValueError):
            resolve_responses_endpoint(
                "responses-compatible",
                "https://user:secret@example.com/v1/responses",
            )

    def test_openai_key_name_cannot_be_selected_for_compatible_provider(self) -> None:
        self.assertEqual(
            "COMPATIBLE_API_KEY",
            resolve_credential_environment("responses-compatible"),
        )
        with self.assertRaisesRegex(ValueError, "OPENAI_API_KEY"):
            resolve_credential_environment(
                "responses-compatible", "OPENAI_API_KEY"
            )

    def test_cli_exposes_provider_contracts_without_project_or_credentials(self) -> None:
        args = build_parser().parse_args(["model", "providers"])
        self.assertEqual("model", args.command)
        self.assertEqual("providers", args.model_command)


if __name__ == "__main__":
    unittest.main()
