"""The three tools and the setup check, against the fake OneCLI in conftest."""

from __future__ import annotations

import json

import pytest
from dify_plugin.errors.tool import ToolProviderCredentialValidationError

import onecli_gateway
from onecli_gateway import CallError, SessionStopped, SetupError, parse_headers, read_settings, redact, send
from provider.onecli import OnecliProvider
from tests.conftest import SERVED_HOST, TOKEN, VAULT_KEY, first_text, text_of
from tools.call_api import CallApiTool
from tools.check_call import CheckCallTool
from tools.list_services import ListServicesTool


def run(tool_class, credentials, **parameters):
    return list(tool_class.from_credentials(credentials).invoke(parameters))


def variables(messages) -> dict:
    return {m.message.variable_name: m.message.variable_value for m in messages if m.type.value == "variable"}


# ---- A call goes through the gateway, and the token stays out of the answer ----


def test_call_reaches_the_api_through_the_gateway(fake):
    messages = run(CallApiTool, fake.credentials, method="GET", url=f"https://{SERVED_HOST}/v1/items?limit=2")

    assert variables(messages)["status"] == 200
    answer = json.loads(variables(messages)["body"])
    assert answer["path"] == "/v1/items?limit=2"
    assert answer["authorization_at_api"] == f"Bearer {VAULT_KEY}"
    assert fake.gateway_calls[0]["host"] == SERVED_HOST


def test_token_is_sent_to_onecli_only_and_never_returned(fake):
    messages = run(CallApiTool, fake.credentials, method="GET", url=f"https://{SERVED_HOST}/v1/items")

    assert TOKEN not in text_of(messages)
    # Every request the plugin made went to the fake OneCLI, with the token as Bearer.
    assert fake.authorization_seen and set(fake.authorization_seen) == {f"Bearer {TOKEN}"}


def test_token_reflected_by_the_api_is_removed_from_the_answer(fake):
    messages = run(CallApiTool, fake.credentials, method="GET", url=f"https://{SERVED_HOST}/reflects-session-token")

    assert variables(messages)["status"] == 200
    assert TOKEN not in text_of(messages)
    assert "[redacted]" in first_text(messages)


def test_post_sends_body_and_headers(fake):
    messages = run(
        CallApiTool,
        fake.credentials,
        method="POST",
        url=f"https://{SERVED_HOST}/v1/items",
        headers='{"X-Test": "1", "Content-Type": "application/json"}',
        body='{"name": "Dana Cohen"}',
    )

    answer = json.loads(variables(messages)["body"])
    assert answer["method"] == "POST"
    assert answer["x_test"] == "1"
    assert answer["body"] == '{"name": "Dana Cohen"}'


def test_service_id_is_passed_to_the_gateway(fake):
    messages = run(
        CallApiTool, fake.credentials, method="GET", url=f"https://{SERVED_HOST}/v1/items", service_id="svc_1"
    )

    assert json.loads(variables(messages)["body"])["service_id"] == "svc_1"


@pytest.mark.parametrize("header", ["Authorization", "authorization", "Proxy-Authorization", "Host", "Cookie"])
def test_caller_cannot_set_the_credential_or_the_host(fake, header):
    messages = run(
        CallApiTool,
        fake.credentials,
        method="GET",
        url=f"https://{SERVED_HOST}/v1/items",
        headers=json.dumps({header: "anything"}),
    )

    assert variables(messages)["sent"] is False
    assert "gateway adds the credential" in first_text(messages)
    assert fake.gateway_calls == []


@pytest.mark.parametrize(
    "url",
    [
        "http://api.example.test/v1/items",  # not https
        "ftp://api.example.test/file",
        "https://user:secret@api.example.test/",  # credentials in the address
        "https:///no-host",
        "api.example.test/v1/items",
    ],
)
def test_bad_addresses_are_refused_before_anything_is_sent(fake, url):
    messages = run(CallApiTool, fake.credentials, method="GET", url=url)

    assert variables(messages)["sent"] is False
    assert fake.gateway_calls == [] and fake.api_calls == []


def test_unknown_method_is_refused(fake):
    messages = run(CallApiTool, fake.credentials, method="TRACE", url=f"https://{SERVED_HOST}/")

    assert variables(messages)["sent"] is False
    assert "method must be one of" in first_text(messages)


def test_redirects_are_not_followed(fake):
    messages = run(CallApiTool, fake.credentials, method="GET", url=f"https://{SERVED_HOST}/redirect")

    assert variables(messages)["status"] == 302


# ---- Refusals and failures give a clear message ----


def test_host_with_no_service_names_the_refusal_and_the_fix(fake):
    messages = run(CallApiTool, fake.credentials, method="GET", url="https://api.other.test/v1/things")

    text = first_text(messages)
    assert variables(messages)["status"] == 403
    assert "refused the call (no_service)" in text
    assert text.count("http://localhost:10254/v/vault_1?add=other") == 1  # said once, not repeated from the body
    assert '"error"' not in text  # the gateway's raw body is not printed after its sentence
    assert "no_service" in variables(messages)["body"]  # and is still in the body variable
    assert "A person can fix this here" not in text  # the gateway's message already has the link


def test_the_apis_own_error_is_not_called_a_gateway_refusal(fake):
    messages = run(CallApiTool, fake.credentials, method="GET", url=f"https://{SERVED_HOST}/upstream-error")

    assert variables(messages)["status"] == 500
    assert "gateway refused" not in first_text(messages)


ALL_TOOLS = (
    (CallApiTool, {"method": "GET", "url": f"https://{SERVED_HOST}/v1/items"}),
    (ListServicesTool, {}),
    (CheckCallTool, {"method": "GET", "url": f"https://{SERVED_HOST}/v1/items"}),
)


@pytest.mark.parametrize(("mode", "expected"), [("paused", "is paused"), ("over", "has ended or run out")])
def test_ended_or_paused_session_fails_the_step_and_says_why(fake, mode, expected):
    fake.mode = mode

    for tool, parameters in ALL_TOOLS:
        with pytest.raises(SessionStopped, match=expected) as raised:
            run(tool, fake.credentials, **parameters)
        assert TOKEN not in str(raised.value), tool.__name__
        assert raised.value.__cause__ is None and raised.value.__suppress_context__  # no token-bearing chain
    assert fake.gateway_calls == []


def test_token_onecli_does_not_know_is_an_answer_not_a_failure(fake):
    fake.mode = "unknown"

    for tool, parameters in ALL_TOOLS:
        messages = run(tool, fake.credentials, **parameters)
        assert "did not accept the session token" in first_text(messages), tool.__name__
        assert TOKEN not in text_of(messages)
    assert fake.gateway_calls == []


def test_unreachable_onecli_says_so_without_the_token(fake):
    credentials = {"session_token": TOKEN, "api_url": "http://127.0.0.1:1"}

    messages = run(ListServicesTool, credentials)

    assert "Could not reach OneCLI at 127.0.0.1:1" in first_text(messages)
    assert TOKEN not in text_of(messages)


def test_slow_api_times_out(fake, monkeypatch):
    monkeypatch.setattr(onecli_gateway, "CALL_TIMEOUT_SECONDS", 0.5)

    messages = run(CallApiTool, fake.credentials, method="GET", url=f"https://{SERVED_HOST}/slow")

    assert variables(messages)["sent"] is False
    assert "got no answer within" in first_text(messages)


def test_every_request_has_a_timeout():
    assert 0 < onecli_gateway.API_TIMEOUT_SECONDS <= 30
    assert 0 < onecli_gateway.CALL_TIMEOUT_SECONDS <= 60


def test_large_answer_is_cut(fake):
    messages = run(CallApiTool, fake.credentials, method="GET", url=f"https://{SERVED_HOST}/big")

    assert len(variables(messages)["body"]) == onecli_gateway.MAX_BODY_BYTES
    assert "was cut after" in first_text(messages)


def test_binary_answer_is_described_not_dumped(fake):
    messages = run(CallApiTool, fake.credentials, method="GET", url=f"https://{SERVED_HOST}/binary")

    assert "300 bytes of application/octet-stream not shown" in first_text(messages)


def test_body_over_one_megabyte_is_refused(fake):
    with pytest.raises(CallError, match="larger than 1 MB"):
        send(read_settings(fake.credentials), "POST", f"https://{SERVED_HOST}/", body="x" * 1_000_001)
    assert fake.gateway_calls == []


# ---- List services and check a call ----


def test_list_services_shows_hosts_and_never_a_key(fake):
    messages = run(ListServicesTool, fake.credentials)

    text = first_text(messages)
    assert 'Agent session "support-bot" on vault "Acme"' in text
    assert "Example API" in text and SERVED_HOST in text and "working" in text
    assert variables(messages)["hosts"] == [SERVED_HOST]
    assert VAULT_KEY not in text_of(messages) and TOKEN not in text_of(messages)


def test_list_services_with_none_says_what_to_do(fake):
    fake.services = []

    messages = run(ListServicesTool, fake.credentials)

    assert "given no services" in first_text(messages)
    assert variables(messages)["service_count"] == 0


def test_check_call_reports_the_decision_and_sends_nothing(fake):
    allowed = run(CheckCallTool, fake.credentials, method="POST", url=f"https://{SERVED_HOST}/v1/items")
    missing = run(CheckCallTool, fake.credentials, method="GET", url="https://api.other.test/v1/things")

    assert variables(allowed)["decision"] == "allowed"
    assert variables(missing)["decision"] == "no_service"
    assert "No service of this agent session" in first_text(missing)
    assert fake.gateway_calls == []


def test_check_call_refuses_a_plain_http_address(fake):
    messages = run(CheckCallTool, fake.credentials, method="GET", url="http://api.example.test/")

    assert "must start with https://" in first_text(messages)
    assert fake.api_calls == []


# ---- The setup screen ----


def test_setup_accepts_a_working_token(fake):
    OnecliProvider().validate_credentials(fake.credentials)

    assert ("GET", "/v2/agent-sessions/me") in fake.api_calls


@pytest.mark.parametrize("token", ["", "oc_key_" + "k" * 40, "oc_auth_" + "a" * 40, "not a token"])
def test_setup_refuses_a_token_of_the_wrong_kind_before_any_call(fake, token):
    with pytest.raises(ToolProviderCredentialValidationError, match="starts with oc_agent_") as raised:
        OnecliProvider().validate_credentials({"session_token": token, "api_url": fake.url})

    assert fake.api_calls == []
    assert token == "" or token not in str(raised.value)


def test_setup_refuses_a_token_onecli_does_not_know(fake):
    with pytest.raises(ToolProviderCredentialValidationError, match="did not accept the session token") as raised:
        OnecliProvider().validate_credentials({"session_token": "oc_agent_" + "x" * 43, "api_url": fake.url})

    assert "oc_agent_x" not in str(raised.value)


@pytest.mark.parametrize("api_url", ["api.onecli.sh", "ftp://api.onecli.sh", "https://user:pw@api.onecli.sh"])
def test_setup_refuses_a_bad_api_address(api_url):
    with pytest.raises(SetupError, match="must look like https://api.onecli.sh"):
        read_settings({"session_token": TOKEN, "api_url": api_url})


def test_empty_api_address_means_onecli_cloud():
    assert read_settings({"session_token": TOKEN}).api_url == "https://api.onecli.sh"
    assert read_settings({"session_token": TOKEN, "api_url": "  "}).api_url == "https://api.onecli.sh"


# ---- Small pieces ----


def test_redact_removes_the_token_and_anything_shaped_like_one():
    text = f"a {TOKEN} b oc_key_abcDEF123 c oc_auth_zzz-9_9 d"

    assert redact(text, TOKEN) == "a [redacted] b [redacted] c [redacted] d"


@pytest.mark.parametrize("raw", ["not json", "[1, 2]", '{"X": {"nested": 1}}', '{"X": "line\\nbreak"}', '{"X": true}'])
def test_bad_headers_are_refused(raw):
    with pytest.raises(CallError):
        parse_headers(raw)


def test_headers_may_be_empty_or_a_json_object():
    assert parse_headers(None) == {} and parse_headers("") == {}
    assert parse_headers('{"Accept": "application/json", "X-Count": 3}') == {
        "Accept": "application/json",
        "X-Count": "3",
    }
