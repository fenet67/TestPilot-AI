"""The in-page script that turns a rendered page into a compact observation.

It runs inside Chromium via ``page.evaluate`` and returns JSON-safe values only:
strings and short arrays. Two rules keep the result usable — collapse whitespace, and
cap every list — so the same payload fits a prompt on Day 8 and a database column on
Day 6.
"""

DOM_SNAPSHOT_SCRIPT = """
() => {
  const MAX_ITEMS = 25;
  const MAX_TEXT = 800;

  const clean = (value) => (value || '').replace(/\\s+/g, ' ').trim();

  const collect = (selector, toText, limit) =>
    Array.from(document.querySelectorAll(selector))
      .map(toText)
      .filter((item) => item)
      .slice(0, limit);

  const nameOf = (el) =>
    clean(
      el.getAttribute('aria-label') ||
        el.getAttribute('placeholder') ||
        el.getAttribute('name') ||
        el.id
    );

  return {
    title: clean(document.title),
    headings: collect('h1, h2, h3', (el) => clean(el.innerText), 20),
    buttons: collect(
      "button, [role='button'], input[type='submit']",
      (el) => clean(el.innerText || el.value),
      MAX_ITEMS
    ),
    links: collect(
      'a[href]',
      (el) => {
        const text = clean(el.innerText);
        const href = el.getAttribute('href');
        return text ? `${text} -> ${href}` : href;
      },
      MAX_ITEMS
    ),
    inputs: collect(
      'input, textarea, select',
      (el) => {
        const name = nameOf(el);
        const type = el.getAttribute('type');
        return `${el.tagName.toLowerCase()}${type ? `[${type}]` : ''}${name ? ` "${name}"` : ''}`;
      },
      MAX_ITEMS
    ),
    text_excerpt: clean(document.body ? document.body.innerText : '').slice(0, MAX_TEXT),
  };
}
"""
