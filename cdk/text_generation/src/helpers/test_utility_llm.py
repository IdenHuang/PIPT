"""Tests that helper calls use the utility model (BedrockUtilityLLMId)
instead of the patient-answer model."""
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

import chat


class TestGetUtilityLlm:
    def test_sends_no_sonnet_thinking_settings(self, monkeypatch):
        captured = {}

        def fake_chat_bedrock(**kwargs):
            captured.update(kwargs)
            return MagicMock()

        monkeypatch.setattr(chat, "ChatBedrock", fake_chat_bedrock)
        chat.get_utility_llm("us.anthropic.claude-haiku-4-5-20251001-v1:0")

        assert captured["model_id"] == "us.anthropic.claude-haiku-4-5-20251001-v1:0"
        assert captured["streaming"] is False
        assert "model_kwargs" not in captured


class TestDecomposeUsesUtilityModel:
    def test_long_message_calls_utility_llm(self, monkeypatch):
        llm = MagicMock()
        llm.invoke.return_value = MagicMock(content='["Do you take any medications?", "Any allergies?"]')
        factory = MagicMock(return_value=llm)
        monkeypatch.setattr(chat, "get_utility_llm", factory)
        monkeypatch.setattr(chat, "get_bedrock_llm", MagicMock(side_effect=AssertionError("Sonnet used")))
        # Other test modules stub langchain_core; provide the one import used here.
        monkeypatch.setitem(sys.modules, "langchain_core.messages", SimpleNamespace(HumanMessage=MagicMock()))

        message = "Hello there, could you tell me which medications you take and whether you have any allergies?"
        intents = chat.decompose_message_intents(message, "utility-model")

        assert intents == ["Do you take any medications?", "Any allergies?"]
        factory.assert_called_once_with(bedrock_llm_id="utility-model", streaming=False)

    def test_short_message_makes_no_call(self, monkeypatch):
        factory = MagicMock()
        monkeypatch.setattr(chat, "get_utility_llm", factory)

        assert chat.decompose_message_intents("Any allergies?", "utility-model") == ["Any allergies?"]
        factory.assert_not_called()


class TestDebriefPassesUtilityLlm:
    def test_grader_receives_utility_llm(self, monkeypatch):
        monkeypatch.setattr(chat, "_claim_debrief", lambda *a, **k: "token")
        monkeypatch.setattr(chat, "_release_debrief_claim", lambda *a, **k: None)
        monkeypatch.setattr(chat, "debrief_exists", lambda *a, **k: False)
        monkeypatch.setattr(chat, "_DebriefClaimHeartbeat", lambda *a, **k: MagicMock())
        monkeypatch.setattr(chat, "derive_patient_mode", lambda g, p: "interview_practice")
        grader = MagicMock(return_value={"ok": True})
        monkeypatch.setattr(chat, "_run_debrief_grader", grader)
        utility_llm = MagicMock()

        chat.generate_debrief(
            session_id="s", simulation_group_id="g", persona_id="p",
            llm=MagicMock(), ddb_table_name="table", utility_llm=utility_llm,
        )
        assert grader.call_args.kwargs["utility_llm"] is utility_llm
