from sluice.tokenizer import EOS, NL, TS


def contains(hay, needle):
    return any(hay[i:i + len(needle)] == needle for i in range(len(hay) - len(needle) + 1))


def test_value_tokens_do_not_depend_on_context(tok):
    """The property copying relies on: a value tokenizes the same wherever it appears."""
    for value in ["imx766", "3840x2160", "-110", "0x8a40d817", "Camera3-Device", "H.264", "hw:0,3"]:
        v = tok.encode_value(value)
        for ctx in [f"sensor {value} failed", f"dev={value}", f"({value})", f"x {value}\ny", f"[{value}] z"]:
            assert contains(tok.encode(ctx)[0], v), (value, ctx)


def test_spaces_inside_a_value_are_ignored(tok):
    assert tok.encode_value("3840 x 2160") == tok.encode_value("3840x2160")
    assert contains(tok.encode("mode 3840 x 2160 failed")[0], tok.encode_value("3840x2160"))


def test_timestamps_and_newlines_are_single_tokens(tok):
    ids, flags = tok.encode("03-14 09:22:51.184  1423 E Tag: a\n<3>[ 5739.303916] drv: b\n2026-12-21T10:00:00.5 c")
    assert ids.count(TS) == 3 and ids.count(NL) == 2
    assert len(ids) == len(flags)


def test_edges_carry_no_whitespace(tok):
    assert tok.encode("  \n hello \n ")[0] == tok.encode("hello")[0]
    assert tok.encode("  hello")[1][0] == 0


def test_record_round_trip(tok):
    rec = {"sub": "camera", "sev": "error", "comp": "Camera3-Device", "evt": "sensor_i2c_fail", "code": "-110", "dev": "imx766"}
    ids = tok.encode_record(rec)
    assert ids[-1] == EOS and tok.decode_record(ids) == rec


def test_unknown_characters_do_not_crash(tok):
    ids, _ = tok.encode("E Tag: caf\u00e9 \u2603 \u4e2d ok")
    assert len(ids) > 5
