"""Development only (imported by dev_gui.py, never by the package): Alt+click on any element of
the app copies one line saying what it is and where the code that made it is, to paste to Claude:

    {Export > HTML | button "Preview" | omr/gui/export_page.py:412 <- omr/gui/page_helpers.py:55 | c87}

Every NiceGUI element records the omr/ lines that created it (the first frames outside NiceGUI);
the page asks the server for them by client and element id. Hold Alt to see the element outlined.
Ctrl+Shift+click does the same and adds the element's HTML after the line.
"""

import sys
from pathlib import Path

import nicegui
from nicegui import Client, app, ui
from nicegui.element import Element

HERE = Path(__file__).resolve().parent
NICEGUI = Path(nicegui.__file__).resolve().parent
FRAMES = 3   # how many omr/ frames are kept (the creating line and the helpers that called it)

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
    const where = await fetch(`/_dev/inspect?client=${window.clientId}&id=${id}`).then(r => r.json());
    const tabs = [...document.querySelectorAll('.q-tab--active')].map(t => t.innerText.trim()).filter(Boolean);
    const text = (el.getAttribute('aria-label') || el.innerText || '').trim().replace(/\\s+/g, ' ').slice(0, 60);
    const line = '{' + [tabs.join(' > ') || '(no tab)', `${where.type} "${text}"`, where.site, `c${id}`].join(' | ') + '}';
    // Ctrl+Shift+click: the element's HTML follows the line (cut at 4000 characters)
    const copied = withHtml ? line + '\\n' + el.outerHTML.slice(0, 4000) : line;
    try { await navigator.clipboard.writeText(copied); } catch (err) { console.log('clipboard refused', err); }
    console.log(copied);
    window.Quasar && window.Quasar.Notify.create({message: 'Copied: ' + line + (withHtml ? ' + HTML' : ''), timeout: 4000});
  }, true);
})();
</script>
"""


def _site() -> str:
    """The omr/ lines that created the element being made: `file:line <- file:line`."""
    sites = []
    frame = sys._getframe(2)   # skip this function and the patched __init__
    while frame and len(sites) < FRAMES:
        path = Path(frame.f_code.co_filename).resolve()
        if HERE / "omr" in path.parents:
            sites.append(f"{path.relative_to(HERE).as_posix()}:{frame.f_lineno}")
        frame = frame.f_back
    return " <- ".join(sites) or "(not from omr/)"


def install() -> None:
    """Patch NiceGUI so that each element remembers where it was made, add the page script and the
    route that answers it. Called once, from dev_gui.py."""
    original = Element.__init__

    def init(self, *args, **kwargs):
        original(self, *args, **kwargs)
        self._dev_site = _site()

    Element.__init__ = init

    @app.get('/_dev/inspect')
    def inspect(client: str, id: int):
        element = Client.instances[client].elements.get(id) if client in Client.instances else None
        return {'site': getattr(element, '_dev_site', '(unknown)'),
                'type': type(element).__name__ if element is not None else '?'}

    ui.add_head_html(JS, shared=True)
