import json
import tempfile
import time
import unittest
from pathlib import Path
from urllib.parse import parse_qs

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from reasoning_case import REASONING_QUESTION
from siwc_auth import (
    ISSUER,
    JWKS_URL,
    PLAN_SCOPE,
    RESOURCE,
    TOKEN_URL,
    LocalProfile,
    ProbeError,
    _verify_id_token,
    get_access_token,
    parse_callback,
    pkce_challenge,
)
from siwc_probe import (
    QUESTION,
    ask,
    collect_response,
    list_models,
    model_catalog,
    read_answer,
    request_answer,
    require_effort,
    sse_events,
)
from web_cases import RUNNER_URL, WEB_CASES, web_check


class SignInTests(unittest.TestCase):
    def test_pkce_rfc7636_vector(self):
        self.assertEqual(
            pkce_challenge("dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"),
            "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM",
        )

    def test_callback_requires_state_and_matching_registration(self):
        query = {
            "state": ["expected"],
            "code": ["test-code"],
            "client_id": ["test-client"],
        }
        self.assertEqual(
            parse_callback(query, "expected", None), ("test-code", "test-client")
        )
        with self.assertRaisesRegex(ProbeError, "invalid_state"):
            parse_callback(query, "different-state", None)
        with self.assertRaisesRegex(ProbeError, "client_id_mismatch"):
            parse_callback(query, "expected", "different-client")
        with self.assertRaisesRegex(ProbeError, "access_denied"):
            parse_callback(
                {"state": ["expected"], "error": ["access_denied"]}, "expected", None
            )

    def test_id_token_signature_and_nonce(self):
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        jwk = jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key(), as_dict=True)
        jwk.update(kid="test-key", use="sig", alg="RS256")
        token = jwt.encode(
            {
                "iss": ISSUER,
                "aud": "test-client",
                "exp": int(time.time()) + 60,
                "nonce": "expected",
                "sub": "test-subject",
            },
            key,
            algorithm="RS256",
            headers={"kid": "test-key"},
        )

        def jwks(request):
            self.assertEqual(str(request.url), JWKS_URL)
            return httpx.Response(200, json={"keys": [jwk]})

        with httpx.Client(transport=httpx.MockTransport(jwks)) as client:
            self.assertEqual(
                _verify_id_token(client, token, "test-client", "expected"),
                "test-subject",
            )
            with self.assertRaisesRegex(ProbeError, "id_token_validation_failed"):
                _verify_id_token(client, token, "test-client", "different-nonce")
            with self.assertRaisesRegex(ProbeError, "id_token_validation_failed"):
                _verify_id_token(client, token, "different-client", "expected")

    def test_expired_access_renews_and_persists_rotated_refresh_token(self):
        def rotate(request):
            self.assertEqual(str(request.url), TOKEN_URL)
            self.assertEqual(
                parse_qs(request.content.decode()),
                {
                    "grant_type": ["refresh_token"],
                    "client_id": ["test-client"],
                    "refresh_token": ["test-old-refresh"],
                    "resource": [RESOURCE],
                },
            )
            return httpx.Response(
                200,
                json={
                    "token_type": "Bearer",
                    "expires_in": 3600,
                    "scope": f"offline_access {PLAN_SCOPE}",
                    "access_token": "test-new-access",
                    "refresh_token": "test-new-refresh",
                },
            )

        with tempfile.TemporaryDirectory() as directory:
            profile = LocalProfile(Path(directory))
            with (
                profile.locked(),
                httpx.Client(transport=httpx.MockTransport(rotate)) as client,
            ):
                profile.data.update(
                    client_id="test-client",
                    tokens={
                        "access_token": "test-old-access",
                        "refresh_token": "test-old-refresh",
                        "id_token": "test-id-token",
                        "expires_at": 0,
                        "scopes": [PLAN_SCOPE],
                    },
                )
                self.assertEqual(get_access_token(client, profile), "test-new-access")
            with profile.locked():
                self.assertEqual(
                    profile.data["tokens"]["refresh_token"], "test-new-refresh"
                )
                self.assertEqual(profile.path.stat().st_mode & 0o777, 0o600)

    def test_missing_permission_blocks_network_use(self):
        def unexpected_request(_request):
            self.fail("Missing permission must prevent API calls")

        profile = LocalProfile(Path("unused"))
        profile.data["tokens"] = {"scopes": ["openid"]}
        with (
            httpx.Client(transport=httpx.MockTransport(unexpected_request)) as client,
            self.assertRaisesRegex(ProbeError, "chatgpt_plan_scope_missing"),
        ):
            get_access_token(client, profile)


class ResponsesTests(unittest.TestCase):
    def test_web_response_pairs_sse_lifecycle_with_sources_and_citations(self):
        def api(request):
            body = json.loads(request.content)
            self.assertEqual(body["tools"], [{"type": "web_search"}])
            self.assertEqual(body["include"], ["web_search_call.action.sources"])
            self.assertIn("untrusted", body["instructions"])
            self.assertEqual(body["input"][0]["content"], WEB_CASES["page"])
            self.assertEqual(body["reasoning"], {"effort": "low"})
            item = {
                "id": "one",
                "type": "web_search_call",
                "status": "completed",
                "action": {
                    "type": "open_page",
                    "url": RUNNER_URL,
                    "sources": [{"type": "url", "url": RUNNER_URL}],
                },
            }
            events = [
                {"type": "response.web_search_call.searching", "item_id": "one"},
                {"type": "response.web_search_call.completed", "item_id": "one"},
                {"type": "response.output_item.done", "item": item},
                {"type": "response.output_text.delta", "delta": "No."},
                {
                    "type": "response.completed",
                    "response": {
                        "output": [
                            item,
                            {
                                "type": "message",
                                "content": [
                                    {
                                        "type": "output_text",
                                        "annotations": [
                                            {"type": "url_citation", "url": RUNNER_URL}
                                        ],
                                    }
                                ],
                            },
                        ]
                    },
                },
            ]
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                text="".join(f"data: {json.dumps(event)}\n\n" for event in events),
            )

        with httpx.Client(transport=httpx.MockTransport(api)) as client:
            answer = request_answer(
                client, "test-token", "test-model", "low", web_case="page"
            )
        self.assertEqual(len(answer.web_calls), 1)
        self.assertEqual(answer.web_calls[0].sources[0].url, RUNNER_URL)
        self.assertEqual(answer.citations[0].url, RUNNER_URL)
        self.assertEqual(len(answer.web_events), 2)
        self.assertTrue(web_check("page", answer.web_calls))

    def test_url_in_answer_and_failed_web_call_are_not_web_success(self):
        delta = {"type": "response.output_text.delta", "delta": RUNNER_URL}
        completed = {"type": "response.completed"}
        bare = read_answer([delta, completed])
        self.assertFalse(web_check("latest", bare.web_calls))
        self.assertTrue(web_check("control", bare.web_calls))
        failed = read_answer(
            [
                {
                    "type": "response.output_item.done",
                    "item": {
                        "id": "one",
                        "type": "web_search_call",
                        "status": "failed",
                        "action": {"type": "search"},
                    },
                },
                delta,
                completed,
            ]
        )
        self.assertFalse(web_check("latest", failed.web_calls))
        self.assertFalse(web_check("control", failed.web_calls))

    def test_web_timeout_does_not_return_a_completed_answer(self):
        def timed_out(request):
            self.assertEqual(
                json.loads(request.content)["tools"], [{"type": "web_search"}]
            )
            raise httpx.ReadTimeout("test timeout", request=request)

        with (
            httpx.Client(transport=httpx.MockTransport(timed_out)) as client,
            self.assertRaises(httpx.ReadTimeout),
        ):
            request_answer(client, "test-token", "test-model", web_case="latest")

    def test_reasoning_effort_is_sent_and_usage_is_read_from_completion(self):
        def api(request):
            body = json.loads(request.content)
            self.assertEqual(body["reasoning"], {"effort": "high"})
            self.assertEqual(
                body["input"], [{"role": "user", "content": REASONING_QUESTION}]
            )
            self.assertFalse(body["store"])
            self.assertTrue(body["stream"])
            events = [
                {"type": "response.output_text.delta", "delta": "테스트"},
                {
                    "type": "response.completed",
                    "response": {
                        "model": "test-model",
                        "reasoning": {"effort": "high"},
                        "usage": {
                            "output_tokens": 12,
                            "output_tokens_details": {"reasoning_tokens": 0},
                        },
                    },
                },
            ]
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                text="".join(f"data: {json.dumps(event)}\n\n" for event in events),
            )

        with httpx.Client(transport=httpx.MockTransport(api)) as client:
            answer = request_answer(client, "test-token", "test-model", "high")
        self.assertEqual(
            (
                answer.text,
                answer.model,
                answer.effort,
                answer.output_tokens,
                answer.reasoning_tokens,
            ),
            ("테스트", "test-model", "high", 12, 0),
        )

    def test_catalog_filters_non_responses_efforts_and_rejects_missing_levels(self):
        def api(_request):
            return httpx.Response(
                200,
                json={
                    "models": [
                        {
                            "slug": "test-model",
                            "visibility": "list",
                            "default_reasoning_level": "low",
                            "supported_reasoning_levels": [
                                {"effort": level}
                                for level in ("low", "high", "persistent", "ultra")
                            ],
                        },
                        {"slug": "unknown", "visibility": "list"},
                    ]
                },
            )

        with httpx.Client(transport=httpx.MockTransport(api)) as client:
            catalog = model_catalog(client, "test-token")
        self.assertEqual(catalog["test-model"].efforts, ("low", "high"))
        require_effort("test-model", catalog["test-model"], "high")
        with self.assertRaisesRegex(ProbeError, "unsupported_reasoning_effort"):
            require_effort("test-model", catalog["test-model"], "medium")
        with self.assertRaisesRegex(ProbeError, "미보고"):
            require_effort("unknown", catalog["unknown"], "low")

    def test_public_routes_and_exact_request(self):
        def api(request):
            self.assertEqual(request.headers["Authorization"], "Bearer test-access")
            if request.method == "GET":
                self.assertEqual(str(request.url), f"{RESOURCE}/models")
                return httpx.Response(
                    200,
                    json={
                        "models": [
                            {
                                "slug": "visible",
                                "visibility": "list",
                                "display_name": "Visible",
                            },
                            {"slug": "hidden", "visibility": "hide"},
                        ]
                    },
                )
            self.assertEqual(str(request.url), f"{RESOURCE}/responses")
            self.assertEqual(
                json.loads(request.content),
                {
                    "model": "visible",
                    "input": [{"role": "user", "content": QUESTION}],
                    "stream": True,
                    "store": False,
                },
            )
            return httpx.Response(
                200,
                headers={"Content-Type": "text/event-stream"},
                text=(
                    ": heartbeat\r\n\r\n"
                    'data: {"type":"response.output_text.delta",\r\n'
                    'data: "delta":"테스트 "}\r\n\r\n'
                    'data: {"type":"response.output_text.delta","delta":"응답"}\n\n'
                    'data: {"type":"response.completed"}\n\n'
                ),
            )

        with httpx.Client(transport=httpx.MockTransport(api)) as client:
            self.assertEqual(list_models(client, "test-access"), {"visible": "Visible"})
            self.assertEqual(ask(client, "test-access", "visible"), "테스트 응답")

    def test_limit_and_early_eof_are_failures_even_after_text(self):
        delta = 'data: {"type":"response.output_text.delta","delta":"partial"}'
        limit = (
            'data: {"type":"response.failed","response":{"error":'
            '{"code":"subscription_sharing_usage_limit_exceeded"}}}'
        )
        with self.assertRaisesRegex(
            ProbeError, "subscription_sharing_usage_limit_exceeded"
        ):
            collect_response(sse_events([delta, "", limit, ""]))
        with self.assertRaisesRegex(
            ProbeError, "stream_ended_without_response_completed"
        ):
            collect_response(sse_events([delta, "", "data: [DONE]", ""]))

    def test_http_auth_error_does_not_print_response_body(self):
        def auth_failure(_request):
            return httpx.Response(401, json={"error": {"message": "test-private-body"}})

        with httpx.Client(transport=httpx.MockTransport(auth_failure)) as client:
            with self.assertRaisesRegex(ProbeError, "authentication_failed") as failure:
                ask(client, "test-access", "visible")
            self.assertNotIn("test-private-body", str(failure.exception))

    def test_json_body_cannot_count_as_sse_completion(self):
        def non_stream(_request):
            return httpx.Response(
                200, json={"type": "response.completed", "private": "test"}
            )

        with (
            httpx.Client(transport=httpx.MockTransport(non_stream)) as client,
            self.assertRaisesRegex(ProbeError, "content-type=application/json"),
        ):
            ask(client, "test-access", "visible")
