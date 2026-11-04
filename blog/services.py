"""
blog/services.py
────────────────
Writing, saving and showing blog posts. BlogPost text uses a few simple marks (the toolbar on the
writing page inserts them) and is turned into safe HTML here: nothing typed can add its own HTML.
"""
import re

from django.utils import timezone
from django.utils.html import escape
from django.utils.safestring import mark_safe
from django.utils.text import slugify

from .models import BlogPost

PER_PAGE = 9


class BlogError(ValueError):
    pass


# ── Text → HTML ──────────────────────────────────────────────────────────────

_LINK = re.compile(r'\[([^\]\n]+)\]\(((?:https?://|/)[^\s)]+)\)')


def _inline(text):
    """Bold, italics and links inside one line; the text is escaped first."""
    s = escape(text)

    def link(m):
        url = m.group(2)
        outside = url.startswith('http')
        extra = ' target="_blank" rel="noopener nofollow"' if outside else ''
        return f'<a href="{url}"{extra}>{m.group(1)}</a>'
    s = _LINK.sub(link, s)
    s = re.sub(r'\*\*(.+?)\*\*', r'<strong>\1</strong>', s)
    s = re.sub(r'(?<![*\w])\*(?!\s)(.+?)(?<!\s)\*(?![*\w])', r'<em>\1</em>', s)
    return s


def render(text):
    """## and ### headings, - or * lists, 1. lists, > quotes, --- lines, and paragraphs (blank line between)."""
    out, items, kind = [], [], None

    def flush():
        nonlocal items, kind
        if items:
            out.append(f'<{kind}>' + ''.join(f'<li>{_inline(i)}</li>' for i in items) + f'</{kind}>')
        items, kind = [], None
    for block in re.split(r'\n\s*\n', (text or '').replace('\r', '').strip()):
        para, quote = [], []
        for line in block.split('\n'):
            s = line.strip()
            bullet = re.match(r'^[-*•]\s+(.+)', s)
            number = re.match(r'^\d+[.)]\s+(.+)', s)
            if bullet or number:
                if para:
                    out.append('<p>' + '<br>'.join(_inline(p) for p in para) + '</p>'); para = []
                want = 'ul' if bullet else 'ol'
                if kind and kind != want:
                    flush()
                kind = want
                items.append((bullet or number).group(1))
                continue
            flush()
            if s.startswith('### '):
                out.append(f'<h3>{_inline(s[4:])}</h3>')
            elif s.startswith('## '):
                out.append(f'<h2>{_inline(s[3:])}</h2>')
            elif s in ('---', '***'):
                out.append('<hr>')
            elif s.startswith('>'):
                quote.append(s.lstrip('> ').strip())
            elif s:
                para.append(s)
        flush()
        if quote:
            out.append('<blockquote>' + '<br>'.join(_inline(q) for q in quote) + '</blockquote>')
        if para:
            out.append('<p>' + '<br>'.join(_inline(p) for p in para) + '</p>')
    return mark_safe(''.join(out))


# ── Reading ──────────────────────────────────────────────────────────────────

def live(tenant):
    return BlogPost.objects.filter(tenant=tenant, status=BlogPost.PUBLISHED, published_at__lte=timezone.now())


def latest(tenant, n=3):
    return list(live(tenant)[:n]) if tenant else []


def categories(tenant):
    return sorted({c for c in live(tenant).values_list('category', flat=True) if c})


def related(post, n=3):
    others = live(post.tenant).exclude(pk=post.pk)
    same = list(others.filter(category=post.category)[:n]) if post.category else []
    return (same + [p for p in others[:n * 2] if p not in same])[:n]


# ── Writing ──────────────────────────────────────────────────────────────────

RESERVED_SLUGS = {'manage', 'feed'}


def _unique_slug(tenant, title, post=None):
    base = slugify(title)[:150] or 'post'
    if base in RESERVED_SLUGS:                       # these are pages of the blog itself
        base = f'{base}-post'
    slug, n = base, 2
    while BlogPost.objects.filter(tenant=tenant, slug=slug).exclude(pk=getattr(post, 'pk', None)).exists():
        slug, n = f'{base}-{n}', n + 1
    return slug


def save_post(tenant, data, files, user, post=None, publish=False):
    """Create or update a post from the writing page. publish=True puts it live (or schedules it)."""
    from datetime import datetime
    from saas_admin.services import PlatformError, _check_image, _slide_files
    title = ' '.join((data.get('title') or '').split())
    body = (data.get('body') or '').strip()
    if not title:
        raise BlogError('Give the post a title.')
    if len(title) > 160:
        raise BlogError('Keep the title to 160 characters or fewer.')
    if publish and len(body.split()) < 5:
        raise BlogError('Write the post before publishing it.')
    upload = files.get('cover')
    if upload:
        try:
            _check_image(upload, 'Cover photo')
        except PlatformError as problem:
            raise BlogError(str(problem))
    when = None
    raw_when = (data.get('published_at') or '').strip()
    if raw_when:
        try:
            when = timezone.make_aware(datetime.fromisoformat(raw_when))
        except ValueError:
            raise BlogError('Check the publishing date and time.')
    new = post is None
    post = post or BlogPost(tenant=tenant, author=user)
    if new or post.title != title:
        post.slug = _unique_slug(tenant, title, None if new else post)
    post.title = title
    post.body = body
    post.excerpt = ' '.join((data.get('excerpt') or '').split())[:300]
    post.category = ' '.join((data.get('category') or '').split())[:40]
    post.featured = bool(data.get('featured'))
    post.author_name = ' '.join((data.get('author_name') or '').split())[:120] or getattr(user, 'display_name', '') or ''
    if upload:
        if post.cover:
            post.cover.delete(save=False)
        post.cover = _slide_files(upload)[0]
    elif data.get('remove_cover') and post.cover:
        post.cover.delete(save=False)
        post.cover = None
    if publish:
        post.status = BlogPost.PUBLISHED
        post.published_at = when or post.published_at or timezone.now()
    elif data.get('unpublish'):
        post.status = BlogPost.DRAFT
    elif when and post.status == BlogPost.PUBLISHED:
        post.published_at = when
    post.save()
    if post.featured:                         # one featured post at a time
        BlogPost.objects.filter(tenant=tenant, featured=True).exclude(pk=post.pk).update(featured=False)
    return post


LIKES_PER_HOUR = 60          # from one internet connection, to stop a script inflating the count


def toggle_like(post, visitor, ip=''):
    """Like the post, or take the like back if this person or browser already liked it. Returns (liked, likes)."""
    from django.core.cache import cache
    from django.db import IntegrityError, transaction
    from django.db.models import F
    from .models import BlogLike
    key = f'blog-likes:{ip}'
    if ip and cache.get(key, 0) >= LIKES_PER_HOUR:
        raise BlogError('Too many likes from this connection. Try again later.')
    with transaction.atomic():
        gone, _ = BlogLike.objects.filter(post=post, visitor=visitor).delete()
        if gone:
            BlogPost.objects.filter(pk=post.pk, likes__gt=0).update(likes=F('likes') - 1)
            liked = False
        else:
            try:
                BlogLike.objects.create(post=post, visitor=visitor)
            except IntegrityError:                     # a double click: already liked
                pass
            else:
                BlogPost.objects.filter(pk=post.pk).update(likes=F('likes') + 1)
            liked = True
    if ip:
        cache.set(key, cache.get(key, 0) + 1, 3600)
    post.refresh_from_db(fields=['likes'])
    return liked, post.likes


def liked_ids(posts, visitor):
    """Which of these posts this person or browser has liked."""
    from .models import BlogLike
    if not visitor or not posts:
        return set()
    return set(BlogLike.objects.filter(visitor=visitor, post__in=posts).values_list('post_id', flat=True))


def has_liked(post, visitor):
    from .models import BlogLike
    return bool(visitor) and BlogLike.objects.filter(post=post, visitor=visitor).exists()


def delete_post(post):
    if post.cover:
        post.cover.delete(save=False)
    post.delete()
