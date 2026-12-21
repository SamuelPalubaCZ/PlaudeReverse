"""Rebuild the self-contained HTML report from the Markdown and verify local evidence links."""
import csv
from html import escape
from html.parser import HTMLParser
from pathlib import Path
import re
from urllib.parse import unquote, urlsplit

import markdown

ROOT = Path(__file__).resolve().parent
ANCHOR = '<a id="audit883"></a>'
EVIDENCE_MARKER = "<!-- evidence-browser -->"


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = set()
        self.urls = []

    def handle_starttag(self, tag, attributes):
        for key, value in attributes:
            if key == "id":
                if value in self.ids:
                    raise ValueError(f"Duplicate HTML anchor: {value}")
                self.ids.add(value)
            if tag == "a" and key == "href":
                self.urls.append(value)


def markdown_with_registry():
    report = (ROOT / "README.md").read_text(encoding="utf-8")
    registry = (ROOT / "zdroje.md").read_text(encoding="utf-8")
    prefix, audit = report.split(ANCHOR, 1)
    registry = re.sub(r"^## ", "### ", registry, flags=re.MULTILINE)
    registry = registry.replace("# Registr zdrojů a vyloučených shod",
                                "## 11. Registr zdrojů a vyloučených shod", 1)
    return prefix + registry.rstrip() + "\n\n" + ANCHOR + audit


def render_markdown(source):
    return markdown.markdown(source, extensions=["tables", "fenced_code", "md_in_html"])


def evidence_browser():
    rows = csv_rows("matice-883.csv")
    entries = []
    for row in rows:
        chapter = escape(row["kapitola_html"], quote=True)
        parts = [
            f'<td><a href="#{chapter}">{escape(row["id"])}</a><br>{escape(row["oblast"])}</td>',
            f'<td>{escape(row["funkce"])}</td>',
            f'<td>{escape(row["typ_důkazu"])}<br>{escape(row["nejlepší_podklad"])}</td>',
            f'<td>{escape(row["co_ověřit"])}</td>',
        ]
        entries.append(f'<tr>{"".join(parts)}</tr>')
    return (
        '<details class="evidence-browser"><summary>Prohledat matici důkazů</summary>'
        '<div id="evidence-filter" hidden><label for="evidence-query">Hledat v matici</label>'
        '<input id="evidence-query" type="search" placeholder="USB, Offscribe, firmware…">'
        '<output id="evidence-count" aria-live="polite"></output></div>'
        '<table><thead><tr><th scope="col">Odkaz a oblast</th><th scope="col">Funkce</th>'
        '<th scope="col">Typ a výsledek důkazu</th><th scope="col">Co ještě ověřit</th>'
        f'</tr></thead><tbody id="evidence-rows">{"".join(entries)}</tbody></table></details>'
    )


def render():
    body = render_markdown(markdown_with_registry()).replace('href="zdroje.md"', 'href="#s11"')
    if body.count(EVIDENCE_MARKER) != 1:
        raise ValueError("Expected one position for the evidence matrix")
    body = body.replace(EVIDENCE_MARKER, evidence_browser())
    body = body.replace('href="README.md"', 'href="#top"')
    body = body.replace("<table>", '<div class="scroll"><table>').replace("</table>", "</table></div>")
    index = []

    def heading(match):
        title = match[1]
        number = re.match(r"(\d+)\. ", title)
        if not number or int(number[1]) != len(index) + 1:
            raise ValueError(f"Missing or out-of-order chapter: {title}")
        anchor = f"s{number[1]}"
        index.append(f'<a href="#{anchor}">{title}</a>')
        return f'<h2 id="{anchor}">{title}</h2>'

    body = re.sub(r"<h2>(.*?)</h2>", heading, body)
    css = (ROOT / "report.css").read_text(encoding="utf-8")
    script = (ROOT / "report.js").read_text(encoding="utf-8")
    navigation = "".join(index)
    return (
        '<!doctype html><html lang="cs"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<title>PLAUD 883 · Technická dokumentace</title>'
        f'<style>{css}</style><main id="top"><nav aria-label="Kapitoly"><b>PLAUD / 883 · P22</b>{navigation}'
        '<a href="#top">↑ Začátek</a><a href="README.md">Zdrojový Markdown</a>'
        f'</nav><article>{body}</article></main><script>{script}</script></html>\n'
    ), len(index)


def verify(page):
    links = Links()
    links.feed(page)
    for url in links.urls:
        parsed = urlsplit(url)
        if parsed.scheme or parsed.netloc:
            continue
        if parsed.path and not (ROOT / unquote(parsed.path)).is_file():
            raise ValueError(f"Missing local target: {url}")
        if not parsed.path and parsed.fragment and unquote(parsed.fragment) not in links.ids:
            raise ValueError(f"Missing local anchor: {url}")

    with (ROOT / "matice-883.csv").open(newline="", encoding="utf-8") as file:
        matrix = list(csv.DictReader(file))
    identifiers = set()
    for row in matrix:
        evidence_id = row["id"]
        if not evidence_id or evidence_id in identifiers or None in row or None in row.values():
            raise ValueError(f"Invalid evidence row: {evidence_id}")
        identifiers.add(evidence_id)
        if row["kapitola_html"] not in links.ids:
            raise ValueError(f"Missing evidence chapter for {evidence_id}: {row['kapitola_html']}")
    return len(matrix)


def csv_rows(name):
    with (ROOT / name).open(newline="", encoding="utf-8") as file:
        rows = list(csv.DictReader(file))
    for line, row in enumerate(rows, start=2):
        if None in row or None in row.values():
            raise ValueError(f"{name}:{line}: incomplete or surplus CSV fields")
    return rows


def verify_measurements():
    measured = csv_rows("mereni.csv")
    measurement_ids = set()
    for row in measured:
        identifier = row["test_id"]
        if not identifier or identifier in measurement_ids or not row["result"]:
            raise ValueError(f"Invalid or duplicate measurement: {identifier}")
        measurement_ids.add(identifier)

    stages = csv_rows("overeni-p22-v2.csv")
    unique_stages = set()
    for row in stages:
        run = row["run_id"]
        key = (run, row["stage"])
        if not row["stage"] or key in unique_stages:
            raise ValueError(f"Missing or duplicate test stage: {key}")
        if run and run not in measurement_ids:
            raise ValueError(f"Unregistered measurement in test protocol: {run}")
        unique_stages.add(key)
    return len(measured), len(stages)


def build_chapter_index(expected_count):
    source = markdown_with_registry()
    pattern = r'(?m)^(?:<a id="[^"]+"></a>\n\n)?## (\d+)\. (.+)$'
    headings = list(re.finditer(pattern, source))
    if [int(heading[1]) for heading in headings] != list(range(1, expected_count + 1)):
        raise ValueError("Chapter index does not match the complete report")

    folder = ROOT / "kapitoly"
    folder.mkdir(exist_ok=True)
    volumes = {}
    anchor_files = {}
    entries = []
    for index, heading in enumerate(headings):
        first = index // 20 * 20 + 1
        last = min(first + 19, expected_count)
        # Keep the last volume name stable when new chapters are appended.
        name = f"{first:03d}-{first + 19:03d}.md"
        number, title = heading.groups()
        anchor = f"s{number}"
        end = headings[index + 1].start() if index + 1 < len(headings) else len(source)
        chunk = f'<a id="{anchor}"></a>\n\n' + source[heading.start():end]
        for item in re.findall(r'<a id="([^"]+)"></a>', chunk):
            anchor_files[item] = name
        volumes.setdefault(name, []).append(chunk)
        entries.append((name, first, last, anchor, title, number))

    def relocate(url, current):
        parsed = urlsplit(url)
        if parsed.scheme or parsed.netloc:
            return url
        if not parsed.path and parsed.fragment:
            if parsed.fragment == "top":
                return "README.md"
            target = anchor_files.get(parsed.fragment)
            if not target:
                raise ValueError(f"Unknown link in chapter index: {url}")
            return url if target == current else target + url
        return "../" + url

    index = [
        "# PLAUD Note Pro 883 / V1.1.6 / P22",
        "",
        "[Celý Markdown](../README.md) · [Interaktivní HTML](../index.html) · "
        "[Matice důkazů](../matice-883.csv) · [Deník měření](../mereni.csv)",
        "",
    ]
    for name, first, last, anchor, title, number in entries:
        if int(number) == first:
            index.extend((f"## Kapitoly {first}–{last}", ""))
        index.append(f"- [{number}. {title}]({name}#{anchor})")
    (folder / "README.md").write_text("\n".join(index) + "\n", encoding="utf-8")
    for name, chunks in volumes.items():
        body = "".join(chunks)
        body = re.sub(r'(\]\()([^\s)]+)(\))',
                      lambda m: m[1] + relocate(m[2], name) + m[3], body)
        body = "[Všechny kapitoly](README.md) · [Celý Markdown](../README.md)\n\n" + body
        if len(body.encode("utf-8")) >= 256 * 1024:
            raise ValueError(f"Reading volume is too large: {name}")
        (folder / name).write_text(body.rstrip() + "\n", encoding="utf-8")


def main():
    page, chapters = render()
    evidence_count = verify(page)
    measurement_count, stage_count = verify_measurements()
    build_chapter_index(chapters)
    (ROOT / "index.html").write_text(page, encoding="utf-8")
    print(f"{chapters} chapters, {evidence_count} evidence rows, {measurement_count} measurements, "
          f"{stage_count} protocol stages; local links and evidence references verified")


if __name__ == "__main__":
    main()
