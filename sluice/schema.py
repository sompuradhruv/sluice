"""Record schema: the contract between the model, the decoder and every consumer.

A record is a flat mapping of at most eleven fields, always emitted in ``KEYS``
order.  Two kinds of field exist and the decoder treats them differently:

* **enum fields** take a value from a closed set (``Schema.enums``).  At decode
  time a token trie makes any other spelling unreachable.
* **copy fields** must be a verbatim, contiguous token span of the input.  At
  decode time the span constraint makes an invented value unreachable.

Adapters may extend the enum sets (a new subsystem brings new event types) but
never the key set, so one decoder serves every adapter.
"""
from __future__ import annotations

from dataclasses import dataclass, field

KEYS = ["sub", "sev", "comp", "evt", "code", "dev", "codec", "res", "fps", "ms", "n"]
ENUM_FIELDS = ("sub", "sev", "evt")
COPY_FIELDS = ("comp", "code", "dev", "codec", "res", "fps", "ms", "n")
REQUIRED = ("sub", "sev", "evt")

FIELD_DOC = {
    "sub": "Subsystem that owns the incident",
    "sev": "Severity of the incident line",
    "comp": "Component that logged it (logcat tag, kernel driver, ticket component)",
    "evt": "Event type",
    "code": "Error / status code exactly as logged",
    "dev": "Device involved (sensor, panel, PCM device)",
    "codec": "Video codec named in the message",
    "res": "Resolution, WxH",
    "fps": "Frame or refresh rate",
    "ms": "Duration in milliseconds",
    "n": "Count (frames, vsyncs, blocks, attempts)",
}

SEVERITIES = ["fatal", "error", "warn"]

BASE_EVENTS = {
    "camera": [
        "sensor_i2c_fail",
        "request_timeout",
        "stream_config_fail",
        "frame_drop",
        "csi_crc_error",
        "af_converge_timeout",
    ],
    "codec": [
        "decoder_init_fail",
        "bitstream_error",
        "unsupported_profile",
        "encoder_frame_drop",
        "output_buffer_timeout",
        "hw_watchdog_reset",
    ],
    "display": [
        "vsync_missed",
        "panel_underrun",
        "mode_set_fail",
        "hwc_validate_fail",
        "link_training_fail",
        "te_timeout",
    ],
}

AUDIO_EVENTS = {
    "audio": [
        "pcm_xrun",
        "route_set_fail",
        "dsp_timeout",
        "codec_reg_fail",
        "stream_open_fail",
        "offload_stall",
    ],
}


@dataclass(frozen=True)
class Schema:
    name: str
    events: dict[str, list[str]]
    severities: list[str] = field(default_factory=lambda: list(SEVERITIES))

    @property
    def enums(self) -> dict[str, list[str]]:
        return {
            "sub": list(self.events),
            "sev": list(self.severities),
            "evt": [e for evs in self.events.values() for e in evs],
        }

    def subsystem_of(self, evt: str) -> str | None:
        for sub, evs in self.events.items():
            if evt in evs:
                return sub
        return None

    def to_json(self) -> dict:
        return {"name": self.name, "enums": self.enums, "events": self.events}


BASE = Schema("base", BASE_EVENTS)
AUDIO = Schema("audio", {**BASE_EVENTS, **AUDIO_EVENTS})
SCHEMAS = {"base": BASE, "audio": AUDIO}


def validate(record: dict, schema: Schema = BASE, source: str | None = None) -> list[str]:
    """Return a list of problems; empty means the record satisfies the schema.

    With ``source`` given, copy fields are also checked for being present in
    the input (whitespace-insensitively) -- the hallucination check.
    """
    problems = []
    for k in record:
        if k not in KEYS:
            problems.append(f"unknown field {k!r}")
    for k in REQUIRED:
        if k not in record:
            problems.append(f"missing required field {k!r}")
    enums = schema.enums
    for k in ENUM_FIELDS:
        if k in record and record[k] not in enums[k]:
            problems.append(f"{k}={record[k]!r} is not in the schema")
    if "sub" in record and "evt" in record:
        owner = schema.subsystem_of(record["evt"])
        if owner is not None and owner != record["sub"]:
            problems.append(f"evt {record['evt']!r} belongs to {owner!r}, not {record['sub']!r}")
    if source is not None:
        squashed = "".join(source.split())
        for k in COPY_FIELDS:
            if k in record and "".join(str(record[k]).split()) not in squashed:
                problems.append(f"{k}={record[k]!r} does not occur in the input")
    return problems


def ordered(record: dict) -> dict:
    """Record with keys in canonical order."""
    return {k: record[k] for k in KEYS if k in record}
