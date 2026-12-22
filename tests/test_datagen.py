from sluice import datagen
from sluice.schema import SCHEMAS, validate


def test_generation_is_deterministic():
    a = [datagen.Generator(3).sample(datagen.events_of("camera")).text for _ in range(3)]
    b = [datagen.Generator(3).sample(datagen.events_of("camera")).text for _ in range(3)]
    assert a[0] == b[0]


def test_copy_values_are_token_spans_of_the_input(tok):
    for subs, schema in ((datagen.BASE_SUBS, "base"), (("audio",), "audio")):
        for ood, noisy in ((False, False), (True, False), (False, True)):
            g = datagen.Generator(11)
            for _ in range(250):
                s = g.sample(datagen.events_of(*subs), ood=ood, noisy=noisy)
                assert datagen.copy_fields_are_spans(s, tok), s
                assert validate(s.record, SCHEMAS[schema], source=s.text) == [], s


def test_held_out_material_is_really_held_out():
    for sub, pools in datagen.DEVICES.items():
        assert not set(pools["train"]) & set(pools["ood"])
    for sub, tags in datagen.TAGS.items():
        assert not set(tags["ood"]) & set(tags["user"] + tags["kernel"])
    g = datagen.Generator(5)
    for _ in range(600):
        s = g.sample(datagen.events_of(*datagen.BASE_SUBS))
        assert "/ood" not in s.meta["template"] and "/fresh" not in s.meta["template"] and "/final" not in s.meta["template"]
        assert s.record["comp"] not in datagen.HELD_OUT_TAGS
        assert s.record.get("dev") not in datagen.HELD_OUT_DEVICES
        assert not (s.record.get("dev") or "x").startswith(("sc", "ar", "rm69", "ili"))  # final-set device families


def test_cue_phrases_only_use_training_vocabulary():
    """Fragment-composed data must not leak wording from the held-out templates."""
    import re
    words = lambda t: set(re.findall(r"[a-z]{4,}", re.sub(r"\{\w+\}", " ", t).lower()))
    for evt, spec in datagen.E.items():
        train = set().union(*(words(t) for t in spec["train"]))
        ood_only = set().union(*(words(t) for t in spec["ood"] + spec.get("fresh", []) + spec.get("final", []))) - train
        cue = set().union(*(words(c) for c in datagen.CUES[evt]))
        assert not cue & ood_only, (evt, cue & ood_only)


def test_every_event_has_a_schema_entry():
    evts = set(SCHEMAS["audio"].enums["evt"])
    assert set(datagen.E) == evts
