from sluice.llm import Cascade, build_prompt, parse_reply
from sluice.schema import SCHEMAS


class FakeExtractor:
    def __init__(self, conf, problems=()):
        self.conf, self.problems = conf, list(problems)

    def extract(self, texts, adapter=None):
        return [{"record": {"sub": "camera", "sev": "error", "evt": "frame_drop"}, "confidence": self.conf, "problems": self.problems}]

    def schema(self, adapter=None):
        return SCHEMAS["base"]


def test_prompt_carries_the_schema():
    p = build_prompt("E Tag: x", SCHEMAS["base"])
    assert "sensor_i2c_fail" in p and "E Tag: x" in p and "Never invent" in p


def test_parse_reply_tolerates_wrapping_and_drops_unknown_keys():
    rec = parse_reply('Sure:\n```json\n{"evt": "frame_drop", "sub": "camera", "sev": "warn", "n": 12, "mood": "bad", "fps": null}\n```')
    assert rec == {"sub": "camera", "sev": "warn", "evt": "frame_drop", "n": "12"}


def test_confident_answers_stay_local():
    called = []
    out = Cascade(FakeExtractor(0.9), 0.5, transport=lambda p: called.append(p)).extract("x")
    assert out["route"] == "local" and not called


def test_unsure_answers_escalate():
    reply = '{"sub": "codec", "sev": "error", "evt": "bitstream_error"}'
    out = Cascade(FakeExtractor(0.2), 0.5, transport=lambda p: reply).extract("x")
    assert out["route"] == "llm" and out["record"]["sub"] == "codec" and out["local_record"]["sub"] == "camera"


def test_failed_escalation_falls_back_to_the_local_answer():
    def boom(prompt):
        raise TimeoutError("no network")
    out = Cascade(FakeExtractor(0.2), 0.5, transport=boom).extract("x")
    assert out["record"]["sub"] == "camera" and "escalation failed" in out["route"]
