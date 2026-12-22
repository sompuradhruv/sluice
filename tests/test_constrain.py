import torch

from sluice import datagen
from sluice.constrain import Grammar
from sluice.decode import extract
from sluice.model import Config, Sluice
from sluice.schema import SCHEMAS, validate
from sluice.tokenizer import EOS


def test_untrained_model_still_emits_valid_records(tok):
    """The guarantee is in the decoder: random weights, yet every record is schema-valid and copies only from the input."""
    torch.manual_seed(0)
    model = Sluice(Config(vocab=len(tok), d=32, heads=2, enc_layers=1, dec_layers=1, ff=64))
    g = datagen.Generator(9)
    texts = [g.sample(datagen.events_of(*datagen.BASE_SUBS), noisy=bool(i % 2)).text for i in range(40)]
    for schema in (SCHEMAS["base"], SCHEMAS["audio"]):
        for text, r in zip(texts, extract(model, tok, texts, schema, constrained=True)):
            assert validate(r.record, schema, source=text) == [], (text, r.record)


def test_unconstrained_random_model_is_not_valid(tok):
    torch.manual_seed(0)
    model = Sluice(Config(vocab=len(tok), d=32, heads=2, enc_layers=1, dec_layers=1, ff=64))
    texts = [datagen.Generator(9).sample(datagen.events_of("camera")).text]
    r = extract(model, tok, texts, SCHEMAS["base"], constrained=False)[0]
    assert validate(r.record, SCHEMAS["base"], source=texts[0]) != []


def test_key_order_and_required_fields(tok):
    g = Grammar(tok, SCHEMAS["base"])
    k = tok.key_id
    assert g.next_keys(-1) == [k["sub"]]                       # must start with sub
    assert g.next_keys(0) == [k["sev"]]                        # then sev
    assert g.next_keys(1) == [k["comp"], k["evt"]]             # comp is optional, evt is not
    assert EOS in g.next_keys(3) and k["code"] in g.next_keys(3)
    assert g.next_keys(len(k) - 1) == [EOS]


def test_event_is_restricted_to_the_chosen_subsystem(tok):
    from sluice.constrain import State
    g = Grammar(tok, SCHEMAS["base"])
    s = State(g, tok.encode("E Tag: x")[0])
    for t in [tok.key_id["sub"], *tok.encode_value("display"), tok.key_id["sev"], *tok.encode_value("warn"), tok.key_id["evt"]]:
        assert t in s.allowed()
        s.advance(t)
    first = {tok.encode_value(e)[0] for e in SCHEMAS["base"].events["display"]}
    assert set(s.allowed()) == first
