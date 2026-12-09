"""
HTML → PDF (wkhtmltopdf), safely.

wkhtmltopdf is a browser. Left at its defaults it runs JavaScript and can read
files on the server, so anything that slipped into a page (a teacher's remark,
say) could pull a file such as .env into the PDF (PYSEC-2026-2860). Every PDF
is therefore made here, with scripts off and local files off. A <base> tag
points the page at the site, so pictures referenced as /media/... load over
the web like in a browser; one that cannot be loaded is left out rather than
failing the whole PDF.
"""
import re

from django.conf import settings

WKHTMLTOPDF = '/usr/bin/wkhtmltopdf'
SAFE_OPTIONS = {
    'disable-javascript': None,
    'disable-local-file-access': None,
    'load-error-handling': 'ignore',
    'load-media-error-handling': 'ignore',
    'quiet': '',
}
A4 = {'print-media-type': None, 'page-size': 'A4', 'margin-top': '5mm', 'margin-bottom': '5mm',
      'margin-left': '5mm', 'margin-right': '5mm'}


_STYLE = re.compile(r'(<style[^>]*>)(.*?)(</style>)', re.S | re.I)
_RULE = re.compile(r'([^{}]+)\{([^{}]*)\}')
_DECL = re.compile(r'(--[\w-]+)\s*:\s*([^;}]+)')
_VAR = re.compile(r'var\(\s*(--[\w-]+)\s*(?:,\s*([^()]*(?:\([^()]*\)[^()]*)*))?\)')
_THEME = re.compile(r'\sdata-theme="([\w-]+)"')


def flatten_css(html):
    """wkhtmltopdf's engine (QtWebKit) predates CSS variables and unprefixed transforms, so a page that uses them
    prints without its colours and with its watermark upright. Write each var(--x) out as its value — the page's
    :root values, then those of the theme the page uses (data-theme="…") — and add -webkit- transforms."""
    styles = ''.join(m.group(2) for m in _STYLE.finditer(html))
    found = _THEME.search(_STYLE.sub('', html))          # the page's own attribute, not the stylesheet's selectors
    theme = found.group(1) if found else None
    values = {}
    for selector, body in _RULE.findall(styles):
        selector = selector.strip()
        applies = selector.endswith(':root') or selector in ('html', 'body') or \
            bool(theme and f'[data-theme="{theme}"]' in selector)
        if applies:
            for name, value in _DECL.findall(body):
                values[name] = value.strip()

    def resolve(text, depth=0):
        if depth > 8 or 'var(' not in text:
            return text
        return resolve(_VAR.sub(lambda m: values.get(m.group(1), (m.group(2) or 'initial').strip()), text), depth + 1)

    def fix_css(css):
        css = resolve(css)
        return re.sub(r'(?<![-\w])(transform(?:-origin)?)\s*:\s*([^;}]+)', r'-webkit-\1:\2;\1:\2', css)

    html = _STYLE.sub(lambda m: m.group(1) + fix_css(m.group(2)) + m.group(3), html)
    return re.sub(r'(style=")([^"]*var\([^"]*)(")', lambda m: m.group(1) + resolve(m.group(2)) + m.group(3), html)


def html_to_pdf(html, **options):
    """PDF bytes for an HTML page. Raises OSError if wkhtmltopdf fails."""
    import pdfkit
    try:
        html = flatten_css(html)
    except Exception:                       # never let the tidy-up stop a PDF: print the page as it is
        import logging
        logging.getLogger(__name__).exception('Could not flatten CSS for a PDF')
    base = f'<base href="{settings.SITE_URL}/">'
    html, found = re.subn(r'(<head[^>]*>)', r'\1' + base, html, count=1, flags=re.I)
    if not found:
        html = base + html
    return pdfkit.from_string(html, False, options={**SAFE_OPTIONS, **options},
                              configuration=pdfkit.configuration(wkhtmltopdf=WKHTMLTOPDF))


def page_count(pdf):
    """How many pages a PDF has (its /Type /Page objects)."""
    return len(re.findall(rb'/Type\s*/Page(?![s\w])', pdf))


ONE_PAGE_ZOOMS = (1, .95, .9, .85, .8, .75, .7, .65, .6, .55, .5, .45, .4)


def html_to_pdf_one_page(html, **options):
    """A report card as a one-page PDF, however long it is: printed at full size when it fits, otherwise a little
    smaller each time until it does (the smallest size is used if nothing fits). Raises OSError like html_to_pdf."""
    pdf = None
    for zoom in ONE_PAGE_ZOOMS:
        page = html
        if zoom != 1:            # wkhtmltopdf's own --zoom does nothing in this build; CSS zoom works in its engine
            page, found = re.subn(r'</head>', f'<style>body{{zoom:{zoom}}}</style></head>', html, count=1, flags=re.I)
            if not found:
                page = f'<style>body{{zoom:{zoom}}}</style>' + html
        pdf = html_to_pdf(page, **options)
        if page_count(pdf) <= 1:
            return pdf
    return pdf
