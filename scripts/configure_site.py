"""Fill in the three things that are yours: your name, your repository and (optionally) your API address.

    python scripts/configure_site.py --name "Ada Lovelace" --github-user ada --repo sluice
    python scripts/configure_site.py --api https://sluice-api-xxxx.onrender.com      # later, once Render shows the URL

Writes web/config.js, the social-preview addresses in web/index.html, and the name in LICENSE.
Run it again at any time; values you do not pass are kept.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--name", help="your name, for the footer and the licence")
    ap.add_argument("--github-user", help="your GitHub user name")
    ap.add_argument("--repo", default="sluice", help="repository name (default: sluice)")
    ap.add_argument("--api", help="base URL of the deployed API, e.g. https://sluice-api.onrender.com")
    ap.add_argument("--site", help="site address, if it is not https://USER.github.io/REPO/")
    a = ap.parse_args()

    cfg_path = ROOT / "web" / "config.js"
    cur = {k: (re.search(rf'^\s*{k}:\s*"([^"]*)"', cfg_path.read_text(), re.M) or [None, ""])[1] for k in ("api", "repo", "author")}
    if a.api is not None:
        cur["api"] = a.api.strip().rstrip("/")
    if a.github_user:
        cur["repo"] = f"https://github.com/{a.github_user}/{a.repo}"
    if a.name:
        cur["author"] = a.name
    q = json.dumps
    cfg_path.write_text(f"""// Site settings.  Edit by hand, or run:  python scripts/configure_site.py --help
window.SLUICE_CONFIG = {{
  // Base URL of the Sluice API (the Render web service), without a trailing slash,
  // e.g. "https://sluice-api.onrender.com".  Leave empty to run the site without a backend.
  api: {q(cur["api"])},
  // Public repository, e.g. "https://github.com/your-name/sluice".  Shown in the header and footer.
  repo: {q(cur["repo"])},
  // Your name, shown in the footer.
  author: {q(cur["author"])},
}};
""")
    site = a.site or (f"https://{a.github_user}.github.io/{a.repo}/" if a.github_user else None)
    if site:
        site = site.rstrip("/") + "/"
        idx = ROOT / "web" / "index.html"
        html = idx.read_text()
        html = re.sub(r'<meta property="og:image" content="[^"]*">', f'<meta property="og:image" content="{site}og.png">', html)
        html = re.sub(r'\n<meta property="og:url" content="[^"]*">', "", html)
        html = html.replace('<meta property="og:type" content="website">', f'<meta property="og:type" content="website">\n<meta property="og:url" content="{site}">')
        idx.write_text(html)
    if a.name:
        lic = ROOT / "LICENSE"
        lic.write_text(re.sub(r"(Copyright \(c\) \d{4}) .*", lambda m: f"{m.group(1)} {a.name}", lic.read_text(), count=1))
    print("web/config.js:", cur)
    if site:
        print("site address used for link previews:", site)


if __name__ == "__main__":
    main()
