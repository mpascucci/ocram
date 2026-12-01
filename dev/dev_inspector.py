"""Development only (imported by dev/dev_gui.py, never by the package): Alt+click on any element of
the app copies one line saying what it is and where the code that made it is, to paste to Claude:

    {Export > HTML | button "Preview" | ocram/gui/export_page.py:412 <- ocram/gui/page_helpers.py:55 | c87}

Every NiceGUI element records the ocram/ lines that created it (the first frames outside NiceGUI);
the page asks the server for them by client and element id. Hold Alt to see the element outlined.
Ctrl+Shift+click does the same and adds the element's HTML after the line.
Ctrl+Alt+click (or Cmd+Alt+click on a Mac) copies a prompt asking to open, in the IDE, the line of code holding the element's
text (found among the creating lines), to edit it by hand; an element without text: a request to support it.
A container (Card, Row...) has no text of its own: the lines it shows are tried in turn against the creating lines.
"""

import functools
import sys
from pathlib import Path

import nicegui
from nicegui import Client, app, ui
from nicegui.element import Element

HERE = Path(__file__).resolve().parent.parent   # the project root (this file is in dev/)
NICEGUI = Path(nicegui.__file__).resolve().parent
FRAMES = 3   # how many ocram/ frames are kept (the creating line and the helpers that called it)

JS = """
<style>
  .dev-inspect-hover { outline: 2px solid #e91e63 !important; outline-offset: -2px; cursor: crosshair; }
</style>
<script>
(() => {
  let last = null;
  const target = (e) => e.target.closest('[id^="c"]');
  const clear = () => { if (last) last.classList.remove('dev-inspect-hover'); last = null; };
  const asked = (e) => e.altKey || (e.ctrlKey && e.shiftKey);   // Alt, or Ctrl+Shift (which adds the HTML)
  const copy = async (text, note) => {
    try { await navigator.clipboard.writeText(text); } catch (err) { console.log('clipboard refused', err); }
    console.log(text);
    window.Quasar && window.Quasar.Notify.create({message: note, timeout: 4000});
  };
  // Ctrl+Alt+click: copies a prompt that asks Claude to open, in the IDE, the line of code holding the
  // element's text, to edit it by hand. An element without text: a request to support it.
  const editText = async (line, where) => {
    if (!where.text) {
      await copy('The dev inspector (Ctrl+Alt+click, dev_inspector.py) found no text in this ' + where.type +
                 ' element: support it too, then open in the IDE the line holding its text: ' + line,
                 'Copied: a request to support ' + where.type + ' elements');
      return;
    }
    const found = where.text_site ? where.text_site : where.site + ' (the text is not on these lines: built from variables or a helper)';
    await copy('Open in the IDE (VS Code, code -g) the line of code holding the text ' + JSON.stringify(where.text) +
               ': ' + found + ' ; I will edit it there. Element: ' + line,
               'Copied: open ' + (where.text_site || where.site));
  };
  document.addEventListener('mouseover', (e) => {
    clear();
    if (!asked(e)) return;
    last = target(e);
    if (last) last.classList.add('dev-inspect-hover');
  }, true);
  document.addEventListener('keyup', (e) => { if (['Alt', 'Control', 'Shift'].includes(e.key)) clear(); }, true);
  document.addEventListener('click', async (e) => {
    if (!asked(e)) return;
    const withHtml = e.ctrlKey && e.shiftKey;
    const el = target(e);
    if (!el) return;
    e.preventDefault(); e.stopPropagation();
    const id = el.id.slice(1);
    const shown = (el.innerText || '').slice(0, 2000);   // for containers, which have no text of their own
    const where = await fetch(`/_dev/inspect?client=${window.clientId}&id=${id}&shown=${encodeURIComponent(shown)}`).then(r => r.json());
    const tabs = [...document.querySelectorAll('.q-tab--active')].map(t => t.innerText.trim()).filter(Boolean);
    const text = (el.getAttribute('aria-label') || el.innerText || '').trim().replace(/\\s+/g, ' ').slice(0, 60);
    const line = '{' + [tabs.join(' > ') || '(no tab)', `${where.type} "${text}"`, where.site, `c${id}`].join(' | ') + '}';
    // Ctrl+Shift+click: the element's HTML follows the line (cut at 4000 characters)
    if ((e.ctrlKey || e.metaKey) && e.altKey) { await editText(line, where); return; }   // Ctrl/Cmd+Alt+click: the text's line
    const copied = withHtml ? line + '\\n' + el.outerHTML.slice(0, 4000) : line;
    try { await navigator.clipboard.writeText(copied); } catch (err) { console.log('clipboard refused', err); }
    console.log(copied);
    window.Quasar && window.Quasar.Notify.create({message: 'Copied: ' + line + (withHtml ? ' + HTML' : ''), timeout: 4000});
  }, true);
})();
</script>
"""


@functools.cache
def _omr_file(filename: str) -> str | None:
    """A code file's path relative to the project if it is in ocram/, else None; cached: resolve() is a
    file-system call, and every element walks the whole stack (uncached it doubled the editor's full
    redraw, measured 2026-11-14: 1377 ms against 708 ms)."""
    path = Path(filename).resolve()
    return path.relative_to(HERE).as_posix() if HERE / "ocram" in path.parents else None


def _site() -> str:
    """The ocram/ lines that created the element being made: `file:line <- file:line`."""
    sites = []
    frame = sys._getframe(2)   # skip this function and the patched __init__
    while frame and len(sites) < FRAMES:
        name = _omr_file(frame.f_code.co_filename)
        if name:
            sites.append(f"{name}:{frame.f_lineno}")
        frame = frame.f_back
    return " <- ".join(sites) or "(not from ocram/)"


def _text_site(site: str, text: str) -> str:
    """Of the creating lines (`file:line <- file:line`), the first whose source, or one of the 3 lines
    after it (a call over several lines), holds the start of the text: `file:line` of that line; else ''."""
    probe = text.strip()[:25]
    if not probe:
        return ""
    for one in site.split(" <- "):
        name, _, number = one.rpartition(":")
        try:
            lines = (HERE / name).read_text(encoding="utf-8").splitlines()
            first = int(number) - 1
        except (OSError, ValueError):
            continue
        for k in range(first, min(first + 4, len(lines))):
            if probe in lines[k]:
                return f"{name}:{k + 1}"
    return ""


def install() -> None:
    """Patch NiceGUI so that each element remembers where it was made, add the page script and the
    route that answers it. Called once, from dev_gui.py."""
    original = Element.__init__

    def init(self, *args, **kwargs):
        original(self, *args, **kwargs)
        self._dev_site = _site()

    Element.__init__ = init

    @app.get('/_dev/inspect')
    def inspect(client: str, id: int, shown: str = ''):
        element = Client.instances[client].elements.get(id) if client in Client.instances else None
        site = getattr(element, '_dev_site', '(unknown)')
        text = str(getattr(element, 'text', '') or '')
        text_site = _text_site(site, text)
        if not text:
            # a container (Card, Row...) has no text of its own: the text it shows, line by line, as the
            # page sent it; the first line found in the creating lines tells where its text is
            for one in shown.splitlines():
                text_site = _text_site(site, one)
                if text_site:
                    text = one.strip()
                    break
        return {'site': site,
                'type': type(element).__name__ if element is not None else '?',
                'text': text, 'text_site': text_site}

    ui.add_head_html(JS, shared=True)
