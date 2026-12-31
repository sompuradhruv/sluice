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
SCRIPTS = {name: (WEB / name).read_text() for name in ("app.js", "guide.js", "stories.js", "diagram.js", "game.js")}


def js_object(source, name):
    """A flat object literal of strings and string lists, e.g. `const VIEWS = { home: [], ... };`, as a dict."""
    body = re.search(rf"const {name} = (\{{.*?\}});", source, re.S).group(1)
    return json.loads(re.sub(r'([{,]\s*)([A-Za-z_]\w*)\s*:', r'\1"\2":', body))


def js_list(source, name):
    return json.loads(re.search(rf"const {name} = (\[.*?\]);", source).group(1))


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
    pages = re.findall(r'^  "([\w/]+)": \["', GUIDE[GUIDE.index("export const PAGES"):GUIDE.index("const BY_TEXT")], re.M)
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
    for gone in ("about/limits", "results/limits", "limits", "about/glossary", "how/glossary", "how/references", "how/history", "results/cascade", "results/finetune", "results/confidence", "results/training"):
        assert gone in old, f"a link to #/{gone} from an earlier version still lands somewhere"
    links = set(re.findall(r'href="#/([\w/]+)"', PAGE)) | {m for name in SCRIPTS for m in re.findall(r'"#/([\w/]+)"', SCRIPTS[name])}
    assert links <= routes(), links - routes()
    for view, subs in js_object(APP, "VIEWS").items():
        section = PAGE[PAGE.index(f'id="v-{view}"'):]
        section = section[:section.index("</section>")]
        assert set(re.findall(r'data-pane="(\w+)"', section)) == set(subs)


def test_every_element_the_scripts_ask_for_is_on_the_page():
    ids = set(re.findall(r'id="([\w-]+)"', PAGE))
    for name, source in SCRIPTS.items():
        asked = set(re.findall(r'\$\("([\w-]+)"\)', source)) | {i for i in re.findall(r'\$\("([\w-]+)" \+', source) if not i.endswith("-")}
        assert asked <= ids, (name, asked - ids)
    for prefix, names in (("mode-", js_list(APP, "MODES")), ("pane-", js_list(APP, "MODES"))):
        assert all(f'id="{prefix}{n}"' in PAGE for n in names)


def test_the_page_stays_short():
    """The site was cut back on purpose: no pager, no glossary page, no second tour button, no tables of figures."""
    for gone in ('id="pager"', 'id="glossary"', 'id="reftbl"', 'id="perftbl"', "Typefaces", "Explain this page", "How was this calculated", "The short version", "Where to look",
                 "<footer", 'class="ways"', 'data-pane="limits"', "What it cannot do"):
        assert gone not in PAGE and gone not in GUIDE, gone
    assert PAGE.count('id="tour-start"') == 1 and "Try it yourself" not in PAGE
    assert PAGE.count("<table") <= 2, "one table each for the revision history and the latest requests"
    words = len(re.sub(r"<[^>]+>", " ", PAGE[PAGE.index("<main"):PAGE.index("</main>")]).split())
    assert words < 900, words


def test_watch_it_write_trace_does_not_change_the_answer():
    """engine.js records the five likeliest pieces per step when asked; the page relies on that changing no pick."""
    engine = (WEB / "engine.js").read_text()
    block = engine[engine.index("if (opts.trace)"):engine.index("steps.push(")]
    assert "pick =" not in block.replace("pick === ", "").replace("i === pick", "") and "cands" in engine[engine.index("steps.push("):][:400]


def test_the_game_draws_held_out_test_lines_and_can_offer_four_choices():
    game = SCRIPTS["game.js"]
    assert 'SPLIT = "test_final"' in game and "ROUNDS = 5" in game
    schema = json.loads((WEB / "model.json").read_text())["schema"]
    names = set(re.findall(r"(\w+): \"", game[game.index("export const EVENT_NAMES"):game.index("const ROUNDS")]))
    assert set(schema["enums"]["evt"]) <= names, set(schema["enums"]["evt"]) - names
    rows = json.loads((WEB / "data" / "samples.json").read_text())
    col = {c: i for i, c in enumerate(rows[0])}
    pool = [r for r in rows[1:] if r[col["split"]] == "test_final"]
    assert len(pool) >= 100
    for r in pool:
        events = schema["events"][r[col["subsystem"]]]
        assert json.loads(r[col["label"]])["evt"] in events and len(events) >= 4, "the right answer and three others from the same part of the device"


def test_what_is_said_about_values_joined_across_a_space_matches_the_database():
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
    assert right > 0
    for doc in (ROOT / "docs" / "templates" / "README.md", ROOT / "README.md"):
        assert f"which it does in {wrong} values of the {len(rows)} final-set answers" in doc.read_text(), doc


def test_prepared_questions_run_and_their_charts_use_the_columns_they_name():
    db = ROOT / "artifacts" / "sluice.db"
    if not db.exists():
        pytest.skip("no evaluation database in this copy")
    con = sqlite3.connect(db)
    ask = APP[APP.index("const ASK = ["):APP.index("function loadScript")]
    queries = [json.loads(f'"{q}"') for q in re.findall(r'sql: "((?:[^"\\]|\\.)*)"', ask)]
    assert len(queries) == 4
    for sql in queries:
        assert con.execute(sql).fetchall(), sql
    mistakes = con.execute(queries[-1]).fetchall()
    assert len(mistakes) == 5 and all(right != said for _, _, right, said in mistakes) and len(re.search(r'table: \[(.*?)\]', ask).group(1).split('", "')) == 4
    final = dict(con.execute("SELECT run_id, exact_match FROM run_split_metrics WHERE split = 'test_final' AND run_id IN ('base', 'baseline')").fetchall())
    assert final["base"] > final["baseline"]


def test_the_note_about_the_rule_program_naming_failures_matches_the_database():
    """The game leaves the rule program out because on the kind of failure alone it is not behind; the guide says so with numbers."""
    db = ROOT / "artifacts" / "sluice.db"
    if not db.exists():
        pytest.skip("no evaluation database in this copy")
    con = sqlite3.connect(db)
    named = {run: con.execute("SELECT AVG(json_extract(s.label, '$.evt') = json_extract(p.pred, '$.evt')) FROM predictions p JOIN samples s ON s.id = p.sample_id "
                              "WHERE p.run_id = ? AND s.split = 'test_final'", (run,)).fetchone()[0] for run in ("base", "baseline")}
    guide = (ROOT / "docs" / "INTERVIEW_GUIDE.md").read_text()
    assert named["baseline"] > named["base"] and f"({100 * named['baseline']:.1f}% against {100 * named['base']:.1f}%)" in guide
    assert "Rule program" not in SCRIPTS["game.js"] and "baseline" not in SCRIPTS["game.js"]


def test_the_intro_shows_the_start_pages_own_example():
    """The intro's highlighted line is the start page's line, its record is copied from the page, and it is skipped off the start page."""
    line = re.search(r'id="intro-line">(.*?)</span>', PAGE).group(1)
    plain = re.sub(r"<[^>]+>", "", line).replace("&lt;", "<").replace("&gt;", ">")
    assert plain == re.search(r'const HOME_LINE = "(.*?)";', APP).group(1)
    assert set(re.findall(r"<mark>(.*?)</mark>", line)) == set(re.findall(r"<mark>(.*?)</mark>", PAGE[PAGE.index('id="h-rec"'):PAGE.index("</dl>", PAGE.index('id="h-rec"'))]))
    intro = (WEB / "intro.js").read_text()
    assert 'getElementById("h-rec")' in intro and len(re.findall(r'^  \[\d+, "s\d", "', intro, re.M)) == 3
    assert 'id="intro" role="dialog" aria-label="Introduction" hidden' in PAGE and "prefers-reduced-motion: reduce" in PAGE[PAGE.index('id="intro"'):PAGE.index("<header")]


def test_the_part_switches_read_four_measured_versions():
    summary = json.loads((WEB / "data" / "summary.json").read_text())
    final = {r["run_id"]: r for r in summary["split_metrics"] if r["split"] == "test_final"}
    runs = js_object(APP, "ABLATION")
    assert set(runs) == {"true,true", "true,false", "false,true", "false,false"} and set(runs.values()) <= set(final)
    full, no_rule, no_copy, neither = (final[runs[k]] for k in ("true,true", "true,false", "false,true", "false,false"))
    assert full["exact_match"] > no_rule["exact_match"] > no_copy["exact_match"] > neither["exact_match"]
    assert full["hallucination_rate"] == 0 and no_rule["hallucination_rate"] > 0 and neither["hallucination_rate"] > no_rule["hallucination_rate"]


def test_language_model_features_stay_hidden_until_the_api_offers_one():
    assert re.search(r'id="so-btn" type="button" hidden', PAGE) and re.search(r'id="askbox" hidden', PAGE) and re.search(r'id="so" class="well so" hidden', PAGE)
    assert "st.llm = info.llm?.enabled ? info.llm : null" in APP and '$("askbox").hidden = !st.llm' in APP and "btn.hidden = !st.llm" in APP
    for key in ("secondop", "askdata"):       # both say the model is hosted elsewhere and that the text is sent to it
        text = re.search(rf'^  {key}: \["[^"]+", "([^"]+)"\]', GUIDE, re.M).group(1)
        assert "sent to that service" in text and "hosted" in text
    assert "not part of the measured tests" in GUIDE

