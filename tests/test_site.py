"""The site's static claims are checked against the model, the database and the guide's own tables."""
import html
import json
import re
import sqlite3
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
PAGE = (WEB / "index.html").read_text()
GUIDE = (WEB / "guide.js").read_text()
APP = (WEB / "app.js").read_text()
SCRIPTS = {name: (WEB / name).read_text() for name in ("app.js", "guide.js", "stories.js", "diagram.js")}


def js_object(source, name):
    """A flat object literal of strings and string lists, e.g. `const VIEWS = { home: [], ... };`, as a dict."""
    body = re.search(rf"const {name} = (\{{.*?\}});", source, re.S).group(1)
    return json.loads(re.sub(r'([{,]\s*)([A-Za-z_]\w*)\s*:', r'\1"\2":', body))


def routes():
    views = js_object(APP, "VIEWS")
    return set(views) | {f"{v}/{s}" for v, subs in views.items() for s in subs}


def model():
    from sluice.runtime_np import NumpyModel
    return NumpyModel.load(WEB / "model.json")


def test_start_page_example_is_what_the_model_really_answers():
    text = html.unescape(re.search(r'<pre class="well" id="h-log">(.*?)</pre>', PAGE, re.S).group(1))
    shown = {k: re.sub(r"<[^>]+>", "", v) for k, v in re.findall(r'<dd data-k="(\w+)">(.*?)</dd>', PAGE)}
    copied = set(re.findall(r'<dd data-k="(\w+)"><mark>', PAGE))
    out = model().extract(text)
    assert {k: str(v) for k, v in out["record"].items()} == shown
    assert all(shown[k] in text for k in copied), "values marked as copied occur in the log line"
    assert f'const HOME_LINE = {json.dumps(text)};' in APP, "the scripted first example is the line the page shows before any script runs"


def test_unrelated_examples_are_lines_the_gate_sets_aside():
    m = model()
    lines = json.loads("[" + re.search(r"const UNRELATED = \[(.*?)\];", APP, re.S).group(1) + "]")
    assert len(lines) >= 3
    for line in lines:
        assert m.extract(line)["relevance"] < m.gate["threshold"], line


def test_every_mark_on_the_page_has_an_explanation():
    keys = set(re.findall(r'^  (\w+): \["', GUIDE, re.M))
    assert len(keys) > 60
    used = set(re.findall(r'data-info="(\w+)"', PAGE)) | set(re.findall(r'": "(\w+)"[,\n ]', GUIDE[GUIDE.index("const BY_TEXT"):GUIDE.index("// ---- \"i\" marks")]))
    for name in ("stories.js", "app.js"):
        used |= set(re.findall(r'info: "(\w+)"', SCRIPTS[name]))
    panel = SCRIPTS["diagram.js"]
    for terms in re.findall(r'\[((?:"\w+"(?:, )?)+)\]\],$', panel[panel.index("const SAY"):panel.index("let state")], re.M):
        used |= set(re.findall(r'"(\w+)"', terms))
    assert used <= keys, used - keys


def test_the_plain_explanations_the_site_was_asked_to_use_are_there():
    info = dict(re.findall(r'^  (\w+): \["[^"]+", "((?:[^"\\]|\\.)*)"\],$', GUIDE, re.M))
    assert "Think of it as the part that reads the message." in info["encoder"]
    assert "one piece at a time" in info["decoder"]
    assert "It does not guarantee that the model chose the correct meaning." in info["constraint"]
    assert "A confident prediction can still be wrong." in info["confidence"]
    assert "different from the extractor's confidence" in info["relevance"]
    assert "A valid record can still describe the wrong incident." in info["valid"]
    # three statements an earlier version got loosely wrong
    assert "before the extractor" not in GUIDE and "set aside instead of reported" in info["gate"]
    assert "Only lines at warning level or worse are examined" in info["wholelog"]
    for text in (PAGE, *SCRIPTS.values()):
        assert "cannot be made up" not in text and "cannot make them up" not in text


def test_tour_and_page_explanations_point_at_pages_that_exist():
    stops = re.findall(r'^  \["([\w/]+)", "', GUIDE[GUIDE.index("export const STOPS"):], re.M)
    pages = re.findall(r'^  "([\w/]+)": \["This page', GUIDE, re.M)
    assert len(stops) >= 8 and set(stops) <= routes() and stops[0] == "home"
    assert set(pages) <= routes() and len(pages) >= 11
    for sentence in re.findall(r'^  \["[\w/]+", "[^"]+", "([^"]+)"\],$', GUIDE[GUIDE.index("export const STOPS"):], re.M):
        assert len(sentence) < 260, "a tour stop is a sentence or two to say aloud"


def test_navigation_and_old_links():
    nav = re.findall(r'<a href="#/(\w+)" data-view="\w+">([^<]+)</a>', PAGE[PAGE.index('<nav class="nav"'):PAGE.index("</nav>")])
    assert [label for _, label in nav] == ["Start", "Try it", "Results", "How it works", "Data", "API"]
    assert {view for view, _ in nav} == set(js_object(APP, "VIEWS"))
    old = js_object(APP, "LEGACY")
    assert set(old.values()) <= routes(), set(old.values()) - routes()
    for gone in ("about/limits", "about/glossary", "results/cascade", "results/finetune", "results/confidence", "results/training"):
        assert gone in old, f"a link to #/{gone} from an earlier version still lands somewhere"
    links = set(re.findall(r'href="#/([\w/]+)"', PAGE)) | {m for name in SCRIPTS for m in re.findall(r'"#/([\w/]+)"', SCRIPTS[name])}
    assert links <= routes(), links - routes()
    for view, subs in js_object(APP, "VIEWS").items():
        section = PAGE[PAGE.index(f'id="v-{view}"'):]
        section = section[:section.index("</section>")]
        if view == "how":
            assert all(f'id="how-{s}"' in section for s in subs)
        else:
            assert set(re.findall(r'data-pane="(\w+)"', section)) == set(subs)


def test_every_element_the_scripts_ask_for_is_on_the_page():
    ids = set(re.findall(r'id="([\w-]+)"', PAGE))
    made = {"lat-live"}                                     # a table cell app.js creates itself
    for name, source in SCRIPTS.items():
        asked = set(re.findall(r'\$\("([\w-]+)"\)', source))
        assert asked <= ids | made, (name, asked - ids - made)
    hosts = js_object(APP, "FIG_HOSTS")
    assert all(f'id="figs-{h}"' in PAGE for h in hosts) and set(hosts.values()) <= set(js_object(APP, "VIEWS")["results"])


def test_hard_limits_on_the_page_are_the_models():
    cfg = json.loads((WEB / "model.json").read_text())["config"]
    assert re.search(r'id="lim-src">(\d+)<', PAGE).group(1) == str(cfg["max_src"])
    assert re.search(r'id="lim-tgt">(\d+)<', PAGE).group(1) == str(cfg["max_tgt"] - 1)


def test_the_sentence_about_values_joined_across_a_space_matches_the_database():
    db = ROOT / "artifacts" / "sluice.db"
    if not db.exists():
        pytest.skip("no evaluation database in this copy")
    right = wrong = 0
    rows = sqlite3.connect(db).execute("SELECT s.text, s.label, p.pred FROM predictions p JOIN samples s ON s.id = p.sample_id WHERE p.run_id = 'base' AND s.split = 'test_final'").fetchall()
    for text, label, pred in rows:
        label, pred = json.loads(label), json.loads(pred)
        for field in ("comp", "code", "dev", "codec", "res", "fps", "ms", "n"):
            value = pred.get(field)
            if value and value not in text:
                assert "".join(value.split()) in "".join(text.split()), "a copied value is a run of the input, spaces aside"
                right += label.get(field) == value
                wrong += label.get(field) != value
    assert f"In the {len(rows)} answers on the final held-out set, {right} values are joined rightly and {wrong} wrongly." in APP


def test_prepared_questions_run_and_their_charts_use_the_columns_they_name():
    db = ROOT / "artifacts" / "sluice.db"
    if not db.exists():
        pytest.skip("no evaluation database in this copy")
    con = sqlite3.connect(db)
    ask = APP[APP.index("const ASK = ["):APP.index("const QUERIES = [")]
    queries = [json.loads(f'"{q}"') for q in re.findall(r'sql: "((?:[^"\\]|\\.)*)"', ask)]
    assert len(queries) == 5
    for sql in queries:
        assert con.execute(sql).fetchall(), sql
    more = APP[APP.index("const QUERIES = ["):APP.index("function loadScript")]
    for sql in re.findall(r'^  \["[^"]+", "((?:[^"\\]|\\.)*)"\],$', more, re.M):
        assert con.execute(json.loads(f'"{sql}"')).fetchall(), sql
    final = dict(con.execute("SELECT run_id, exact_match FROM run_split_metrics WHERE split = 'test_final' AND run_id IN ('base', 'baseline')").fetchall())
    assert final["base"] > final["baseline"]
