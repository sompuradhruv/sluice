"""The site's static claims are checked against the model and the guide's own tables."""
import html
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAGE = (ROOT / "web" / "index.html").read_text()
GUIDE = (ROOT / "web" / "guide.js").read_text()


def test_start_page_example_is_what_the_model_really_answers():
    from sluice.runtime_np import NumpyModel
    text = html.unescape(re.search(r'<pre class="well" id="h-log">(.*?)</pre>', PAGE, re.S).group(1))
    shown = {k: re.sub(r"<[^>]+>", "", v) for k, v in re.findall(r'<dd data-k="(\w+)">(.*?)</dd>', PAGE)}
    copied = set(re.findall(r'<dd data-k="(\w+)"><mark>', PAGE))
    out = NumpyModel.load(ROOT / "web" / "model.json").extract(text)
    assert {k: str(v) for k, v in out["record"].items()} == shown
    assert all(shown[k] in text for k in copied), "values marked as copied occur in the log line"


def test_every_mark_on_the_page_has_an_explanation():
    keys = set(re.findall(r'^  (\w+): \["', GUIDE, re.M))
    assert len(keys) > 40
    used = set(re.findall(r'data-info="(\w+)"', PAGE)) | set(re.findall(r'": "(\w+)"[,\n ]', GUIDE[GUIDE.index("const BY_TEXT"):GUIDE.index("// ---- \"i\" marks")]))
    assert used <= keys, used - keys


def test_tour_and_page_explanations_point_at_pages_that_exist():
    app = (ROOT / "web" / "app.js").read_text()
    views = json.loads(re.search(r"const VIEWS = (\{.*?\});", app).group(1).replace("home:", '"home":').replace("try:", '"try":').replace("results:", '"results":')
                       .replace("how:", '"how":').replace("data:", '"data":').replace("api:", '"api":').replace("about:", '"about":'))
    routes = {v for v in views} | {f"{v}/{s}" for v, subs in views.items() for s in subs}
    stops = re.findall(r'^  \["([\w/]+)", "', GUIDE[GUIDE.index("export const STOPS"):], re.M)
    pages = re.findall(r'^  "([\w/]+)": \["This page', GUIDE, re.M)
    assert len(stops) >= 8 and set(stops) <= routes and stops[0] == "home"
    assert set(pages) <= routes and len(pages) >= 14
    for sentence in re.findall(r'^  \["[\w/]+", "[^"]+", "([^"]+)"\],$', GUIDE[GUIDE.index("export const STOPS"):], re.M):
        assert len(sentence) < 260, "a tour stop is one or two sentences to say aloud"
