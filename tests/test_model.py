import copy

import torch

from sluice.model import Config, Sluice, add_lora, apply_lora_state, count_params, lora_state, merge_lora


def tiny(vocab=60):
    torch.manual_seed(0)
    return Sluice(Config(vocab=vocab, d=32, heads=2, enc_layers=1, dec_layers=1, ff=64)).eval()


def batch(vocab=60):
    g = torch.Generator().manual_seed(1)
    src = torch.randint(6, vocab, (4, 12), generator=g)
    return src, torch.randint(0, 2, (4, 12), generator=g), torch.randint(6, vocab, (4, 7), generator=g)


def test_output_is_a_probability_distribution():
    m = tiny()
    p = m(*batch())
    assert p.shape == (4, 7, 60)
    assert torch.allclose(p.sum(-1), torch.ones(4, 7), atol=1e-5)


def test_padding_does_not_change_the_result():
    m = tiny()
    src, flags, tgt = batch()
    a = m(src[:1], flags[:1], tgt[:1])
    pad = torch.zeros(1, 5, dtype=torch.long)
    b = m(torch.cat([src[:1], pad], 1), torch.cat([flags[:1], pad], 1), tgt[:1])
    assert torch.allclose(a, b, atol=1e-5)


def test_it_learns():
    m = tiny().train()
    src, flags, tgt = batch()
    opt = torch.optim.AdamW(m.parameters(), lr=3e-3)
    first = None
    for _ in range(40):
        loss = m.loss(src, flags, tgt[:, :-1], tgt[:, 1:])
        first = first or loss.item()
        opt.zero_grad(); loss.backward(); opt.step()
    assert loss.item() < 0.6 * first


def test_lora_starts_as_identity_trains_only_adapters_and_merges_exactly():
    base = tiny()
    x = batch()
    before = base(*x)
    m = copy.deepcopy(base)
    wrapped = add_lora(m, r=4, alpha=8, targets="attn_ff")
    assert wrapped and torch.allclose(m(*x), before, atol=1e-6)          # B = 0 at init
    trainable = count_params(m, trainable_only=True)
    assert 0 < trainable < 0.35 * count_params(base)
    for mod in m.modules():                                              # pretend we trained
        if hasattr(mod, "B"):
            torch.nn.init.normal_(mod.B, std=0.05)
    adapted = m(*x)
    assert not torch.allclose(adapted, before, atol=1e-4)
    state = lora_state(m)
    merge_lora(m)
    assert torch.allclose(m(*x), adapted, atol=1e-5)                     # merged == unmerged
    fresh = copy.deepcopy(base)
    apply_lora_state(fresh, state)
    assert torch.allclose(fresh(*x), adapted, atol=1e-5)                 # adapter file alone reproduces it
    assert torch.allclose(base(*x), before)                              # base untouched
