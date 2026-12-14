"""
Nemotron "thinking off" flag and the per-call usage log. No live model calls:
clients point at an unroutable local URL and requests are never sent.
"""
import importlib.util
import json
import logging
import pathlib
import warnings
from unittest.mock import patch

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from app.services.llm import client as client_module
from app.services.llm.client import LLMClient, llm_usage_counts, nemotron_extra_body

NEMOTRON = "nvidia/nemotron-3.5-super-vl-120b-a12b"
OTHER = "meta/llama-3.3-70b-instruct"
FAKE_URL = "http://127.0.0.1:9/v1"  # never contacted


def _nvidia(model: str) -> LLMClient:
    return LLMClient(provider="nvidia", api_key="test-key-not-real", model=model, base_url=FAKE_URL)


def _payload(model: str) -> dict:
    return _nvidia(model).client._get_request_payload([HumanMessage(content="hi")])


def test_nemotron_payload_carries_enable_thinking_false():
    payload = _payload(NEMOTRON)
    assert payload["extra_body"] == {"chat_template_kwargs": {"enable_thinking": False}}


def test_non_nemotron_payload_has_no_thinking_flag():
    payload = _payload(OTHER)
    assert not payload.get("extra_body")
    assert "enable_thinking" not in json.dumps(payload, default=str)


def test_old_thinking_key_is_gone():
    payload = _payload(NEMOTRON)
    kwargs = payload["extra_body"]["chat_template_kwargs"]
    assert "thinking" not in kwargs
    source = pathlib.Path(client_module.__file__).read_text(encoding="utf-8")
    assert '{"thinking": False}' not in source
    assert "model_kwargs" not in source


def test_extra_body_is_the_explicit_parameter_not_model_kwargs():
    chat_model = _nvidia(NEMOTRON).client
    assert chat_model.extra_body == {"chat_template_kwargs": {"enable_thinking": False}}
    assert "extra_body" not in (chat_model.model_kwargs or {})


def test_nemotron_extra_body_returns_a_fresh_dict():
    a = nemotron_extra_body(NEMOTRON)
    a["chat_template_kwargs"]["enable_thinking"] = True
    assert nemotron_extra_body(NEMOTRON) == {"chat_template_kwargs": {"enable_thinking": False}}
    assert nemotron_extra_body("NVIDIA/NEMOTRON-X") is not None  # case-insensitive, as before
    assert nemotron_extra_body(OTHER) is None


@pytest.mark.parametrize("model", [NEMOTRON, OTHER])
def test_no_library_warning_on_construction(model):
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        _nvidia(model).client
    assert [str(w.message) for w in caught] == []


SECRET_REPLY = "Your booking for Vedant Shinde at 9876543210 is set."
SECRET_THOUGHTS = "The caller Vedant wants the skin doctor."


def _response(**extra):
    return AIMessage(
        content=SECRET_REPLY,
        additional_kwargs=extra,
        usage_metadata={
            "input_tokens": 1200,
            "output_tokens": 37,
            "total_tokens": 1237,
            "output_token_details": {"reasoning": 12},
        },
    )


def test_usage_counts_values():
    assert llm_usage_counts(_response(), "nvidia") == {
        "completion_tokens": 37,
        "reasoning_tokens": 12,
        "reasoning_field": "not_exposed",
        "think_tags": False,
    }
    groq = llm_usage_counts(_response(reasoning_content=SECRET_THOUGHTS), "groq")
    assert groq["reasoning_field"] == "yes"
    assert llm_usage_counts(AIMessage(content="ok"), "groq") == {
        "completion_tokens": None,
        "reasoning_tokens": None,
        "reasoning_field": "no",
        "think_tags": False,
    }
    assert llm_usage_counts(AIMessage(content="<think>x</think>ok"), "nvidia")["think_tags"] is True


class _FakeBound:
    def __init__(self, response):
        self.response = response

    async def ainvoke(self, messages):
        return self.response


class _FakeChat:
    def __init__(self, response):
        self.response = response

    def bind_tools(self, tools):
        return _FakeBound(self.response)


@pytest.mark.asyncio
async def test_log_line_has_counts_and_no_content(caplog):
    llm = _nvidia(NEMOTRON)
    response = _response(reasoning_content=SECRET_THOUGHTS)
    response.content = f"<think>{SECRET_THOUGHTS}</think>{SECRET_REPLY}"
    llm._client = _FakeChat(response)
    caplog.set_level(logging.INFO, logger="app.services.llm.client")

    result = await llm.ainvoke_with_tools([HumanMessage(content="My name is Vedant Shinde")])

    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("LLM usage:")]
    assert lines == [
        f"LLM usage: provider=nvidia model={NEMOTRON} operation=chat_with_tools "
        "completion_tokens=37 reasoning_tokens=12 reasoning_field=yes think_tags=True"
    ]
    for text in ("Vedant", "Shinde", "9876543210", "skin doctor", "booking for"):
        assert text not in lines[0]
    assert result.content == SECRET_REPLY  # think tags still stripped after logging


def test_check_script_dry_run_makes_no_calls(capsys):
    path = pathlib.Path(__file__).resolve().parent.parent / "scripts" / "llm_thinking_check.py"
    spec = importlib.util.spec_from_file_location("llm_thinking_check", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    with (
        patch("sys.argv", ["llm_thinking_check.py"]),
        patch.object(module, "run_all", side_effect=AssertionError("live run without --confirm")),
        patch.object(module, "build_chat_model", side_effect=AssertionError("client built")),
    ):
        assert module.main() == 0
    out = capsys.readouterr().out
    assert "Dry run: no model calls made." in out
    assert "enable_thinking" in out and "'thinking': False" in out
    assert "key" not in out.lower() and "http" not in out.lower()
