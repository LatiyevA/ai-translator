"""The doubtful places of a translation as a page to read in a browser, on a phone too, and to tick off."""

import hashlib
from collections import Counter
from collections.abc import Iterable
from html import escape
from pathlib import Path
from typing import NamedTuple

from .fixes import phrase_of
from .glosses import explained, plain

_STYLE = """:root{color-scheme:light dark}
body{max-width:46rem;margin:0 auto;padding:1rem;font:1rem/1.5 system-ui,sans-serif}
h1{font-size:1.4rem}
form{position:sticky;top:0;padding:.5rem 0;background:Canvas;border-bottom:1px solid GrayText}
form label{display:inline-block;margin-right:1rem}
button{font:inherit;margin:.5rem 0}
article{margin:1rem 0;padding:.5rem 1rem;border-left:4px solid GrayText}
article p{margin:.3rem 0;overflow-wrap:anywhere}
.where{color:GrayText;font-size:.875rem}
.reason{font-weight:600}
.source{color:GrayText}
article.done{opacity:.45}
article.other,article.done.hidden{display:none}
@media print{form{display:none}}"""

# What is ticked stays in the browser, so a long list can be gone through in several evenings.
_SCRIPT = """const store = document.documentElement.id, places = [...document.querySelectorAll("article")];
let done = new Set();
try { done = new Set(JSON.parse(localStorage.getItem(store)) || []); } catch {}
const show = () => {
  const kinds = new Set([...document.querySelectorAll("[data-kind]:checked")].map(box => box.dataset.kind));
  const hidden = document.getElementById("hide").checked;
  for (const place of places) {
    place.classList.toggle("other", !kinds.has(place.dataset.of));
    place.classList.toggle("done", place.querySelector("input").checked);
    place.classList.toggle("hidden", hidden);
  }
  document.getElementById("left").textContent = places.filter(place => !place.querySelector("input").checked).length;
};
for (const place of places) place.querySelector("input").checked = done.has(place.id);
document.addEventListener("change", ({target}) => {
  const place = target.closest("article");
  if (place) {
    target.checked ? done.add(place.id) : done.delete(place.id);
    try { localStorage.setItem(store, JSON.stringify([...done])); } catch {}
  }
  show();
});
document.getElementById("save")?.addEventListener("click", () => {
  // One line for a paragraph: every line is a request of its own.
  const wishes = new Map();
  for (const place of places) {
    const {phrase, remark} = place.dataset;
    if (!phrase || place.classList.contains("other") || place.querySelector("input").checked) continue;
    wishes.set(phrase, (wishes.get(phrase) || new Set()).add(remark));
  }
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([...wishes].map(([phrase, remarks]) => `${phrase} => ${[...remarks].join(" ")}\\n`), {type: "text/plain"}));
  link.download = "fix.txt";
  link.click();
});
document.querySelector("form").hidden = false;
show();"""


_PHRASE = 100
_SAVE = '<br><button type="button" id="save">Сохранить неотмеченные для --fix-file</button>'


class Doubt(NamedTuple):
    kind: str
    where: str
    reason: str
    translation: str
    source: str
    # What the model is to mend, when a new translation of the paragraph may help.
    remark: str = ""


def _joined(text: str) -> str:
    # A lone surrogate or a control character of a broken book can't be in a page.
    return escape("".join(char for char in " ".join(text.split()) if char.isprintable()))


def write_page(path: Path, title: str, summary: str, doubts: Iterable[Doubt], names: dict[str, str]) -> None:
    rows, taken, wishes = [], Counter[str](), 0
    kinds = Counter[str]()
    for doubt in doubts:
        kinds[doubt.kind] += 1
        # A place keeps its tick in a list made again after some of the others were mended.
        name = hashlib.sha256("\n".join((plain(doubt.reason), doubt.translation, doubt.source)).encode("utf-8", "replace")).hexdigest()[:16]
        taken[name] += 1
        texts = "".join(f'<p class="{style}"{language}>{_joined(text)}</p>' for style, language, text in (
            ("translation", "", doubt.translation), ("source", ' lang="zh"', doubt.source)) if text.strip())
        phrase = phrase_of(doubt.source)[:_PHRASE] if doubt.remark else ""
        wish = f' data-phrase="{_joined(phrase)}" data-remark="{_joined(doubt.remark)}"' if phrase else ""
        wishes += bool(phrase)
        rows.append(f'<article id="p{name}-{taken[name]}" data-of="{escape(doubt.kind)}"{wish}><p class="where"><label><input type="checkbox"> '
                    f'{_joined(doubt.where)}</label></p><p class="reason">{_joined(explained(doubt.reason))}</p>{texts}</article>')
    boxes = "".join(f'<label><input type="checkbox" data-kind="{escape(kind)}" checked> {_joined(names.get(kind, kind))} ({count})</label>'
                    for kind, count in kinds.most_common())
    store = hashlib.sha256(title.encode("utf-8", "replace")).hexdigest()[:16]
    page = (f'<!DOCTYPE html>\n<html lang="ru" id="places-{store}"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width, initial-scale=1"><title>{_joined(title)}</title><style>{_STYLE}</style></head><body>'
            f'<h1>{_joined(title)}</h1><p>{_joined(summary)}</p>'
            f'<form hidden>Осталось: <b id="left"></b><br>{boxes}<br><label><input type="checkbox" id="hide"> скрыть отмеченные</label>{_SAVE if wishes else ""}</form>'
            f'{"".join(rows)}<script>{_SCRIPT}</script></body></html>\n')
    path.write_text(page, encoding="utf-8")
