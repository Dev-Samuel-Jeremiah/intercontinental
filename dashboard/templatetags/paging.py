"""
Pagination for any list on any page, from the template alone.

    {% paginate rows %}                     rows becomes this page's 50 rows (only those are fetched)
    {% for r in rows %} … {% endfor %}
    {% pager %}                             "Showing 1–50 of 340" and the page links (hidden when one page is enough)
    {{ rows_count }}                        the size of the whole list (rows|length is now only this page)
    {{ forloop.counter|add:rows_offset }}   numbering that carries on across pages (51, 52… on page 2)

    {% paginate rep.logs 25 as logs %}      a dotted list, 25 a page, under a new name
    {% paginate items 30 key="hp" %}        a second list on the same page uses its own ?hp= number
    {% pager key="hp" %}

Search words and filters in the address are kept when moving between pages. ?all=1 shows the whole list (up to
5,000 rows), which the Excel / CSV / Print buttons on tables use. It is a built-in tag (no {% load %}).
"""
from django import template
from django.core.paginator import Paginator
from django.template.base import token_kwargs
from django.utils.html import format_html

register = template.Library()

PER_PAGE = 50
EVERYTHING = 5000              # ?all=1: the whole list in one page, for the Excel / CSV / Print buttons


class PaginateNode(template.Node):

    def __init__(self, source, per, name, key):
        self.source, self.per, self.name, self.key = source, per, name, key

    def render(self, context):
        items = self.source.resolve(context, ignore_failures=True)
        if items is None:
            return ''
        per = int(self.per.resolve(context)) if self.per else PER_PAGE
        key = self.key.resolve(context) if self.key else 'page'
        request = context.get('request')
        if request is not None and request.GET.get('all') == '1':
            per = EVERYTHING                                   # download / print the whole list (the table tools)
        number = request.GET.get(key) if request is not None else None
        if getattr(items, 'ordered', True) is False:
            items = items.order_by('pk')                       # a steady order, so no row is on two pages or none
        page = Paginator(items, per).get_page(number)
        context[self.name] = page.object_list
        context[self.name + '_count'] = page.paginator.count   # the whole list's size, for "123 records" lines
        context[self.name + '_offset'] = page.start_index() - 1 if page.paginator.count else 0   # numbering: 51, 52…
        pages = context.get('_pages')
        if pages is None:
            pages = {}
            context.dicts[0]['_pages'] = pages                 # visible to {% pager %} anywhere on the page
        pages[key] = page
        return ''


@register.tag
def paginate(parser, token):
    bits = token.split_contents()[1:]
    if not bits:
        raise template.TemplateSyntaxError('{% paginate %} needs a list, e.g. {% paginate rows %}')
    source = parser.compile_filter(bits.pop(0))
    per = name = None
    if bits and bits[0] != 'as' and '=' not in bits[0]:
        per = parser.compile_filter(bits.pop(0))
    if len(bits) >= 2 and bits[0] == 'as':
        name = bits[1]
        bits = bits[2:]
    kwargs = token_kwargs(bits, parser) if bits else {}
    if bits:
        raise template.TemplateSyntaxError(f'{{% paginate %}} does not understand: {" ".join(bits)}')
    if name is None:
        if '.' in source.token or '|' in source.token:
            raise template.TemplateSyntaxError('{% paginate a.b %} needs a name: {% paginate a.b as rows %}')
        name = source.token
    return PaginateNode(source, per, name, kwargs.get('key'))


def _link(request, key, number):
    query = request.GET.copy()
    query[key] = number
    return '?' + query.urlencode()


@register.simple_tag(takes_context=True)
def pager(context, key='page'):
    page = (context.get('_pages') or {}).get(key)
    request = context.get('request')
    if page is None or request is None or not page.has_other_pages():
        return ''
    n, last = page.number, page.paginator.num_pages
    shown = sorted({1, last, *range(max(1, n - 2), min(last, n + 2) + 1)})
    parts, before = [], 0
    for i in shown:
        if before and i - before > 1:
            parts.append(format_html('<span class="pg-gap">…</span>'))
        if i == n:
            parts.append(format_html('<span class="pg-btn on" aria-current="page">{}</span>', i))
        else:
            parts.append(format_html('<a class="pg-btn" href="{}">{}</a>', _link(request, key, i), i))
        before = i
    prev = (format_html('<a class="pg-btn" href="{}" rel="prev" aria-label="Previous page">‹ Prev</a>',
                        _link(request, key, n - 1)) if page.has_previous()
            else format_html('<span class="pg-btn off">‹ Prev</span>'))
    nxt = (format_html('<a class="pg-btn" href="{}" rel="next" aria-label="Next page">Next ›</a>',
                       _link(request, key, n + 1)) if page.has_next()
           else format_html('<span class="pg-btn off">Next ›</span>'))
    return format_html(
        '<nav class="pg" aria-label="Pages"><span class="pg-info">Showing {}–{} of {}</span>'
        '<span class="pg-links">{}{}{}</span></nav>',
        page.start_index(), page.end_index(), page.paginator.count,
        prev, format_html(''.join(str(p) for p in parts)), nxt)
