"""
blog/views.py
─────────────
Public: the blog (/blog/) and each post. Administrators: the list of posts, the writing page with
a live preview, and delete.
"""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import F, Q
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_POST

from . import services as svc
from .models import BlogPost


def can_write(user):
    return getattr(user, 'is_authenticated', False) and (
        user.is_superuser or (getattr(user, 'staff', None) is not None and user.staff.role == 'ADMIN'))


def _deny(request):
    messages.error(request, 'Only a school administrator can write blog posts.')
    return redirect('dashboard:router')


# ── Public ───────────────────────────────────────────────────────────────────

def blog_list(request):
    tenant = getattr(request, 'tenant', None)
    if tenant is None:
        raise Http404
    q, category = request.GET.get('q', '').strip()[:80], request.GET.get('category', '').strip()[:40]
    posts = svc.live(tenant)
    if category:
        posts = posts.filter(category__iexact=category)
    if q:
        for word in q.split()[:6]:
            posts = posts.filter(Q(title__icontains=word) | Q(excerpt__icontains=word) | Q(body__icontains=word))
    page = Paginator(posts, svc.PER_PAGE).get_page(request.GET.get('page'))
    featured = None
    if page.number == 1 and not q and not category:
        featured = svc.live(tenant).filter(featured=True).first() or (page.object_list[0] if page.object_list else None)
    items = [p for p in page.object_list if p != featured]
    from saas_admin.services import landing_content
    return render(request, 'blog/list.html', {
        'page': page, 'items': items, 'featured': featured, 'q': q, 'category': category,
        'categories': svc.categories(tenant), 'home': landing_content(tenant),
    })


VISITOR_COOKIE = 'blog_visitor'


def _visitor(request):
    """Who is liking: the signed-in person, or this browser's own random token (None if it has none yet)."""
    if request.user.is_authenticated:
        return f'u{request.user.pk}'
    token = request.COOKIES.get(VISITOR_COOKIE, '')
    return f'v{token}' if token.isalnum() and len(token) == 32 else None


def _remember_browser(request, response):
    if not request.user.is_authenticated and not _visitor(request):
        import uuid
        response.set_cookie(VISITOR_COOKIE, uuid.uuid4().hex, max_age=365 * 24 * 3600, samesite='Lax',
                            secure=request.is_secure(), httponly=True)
    return response


@ensure_csrf_cookie
def blog_post(request, slug):
    tenant = getattr(request, 'tenant', None)
    post = get_object_or_404(BlogPost, tenant=tenant, slug=slug)
    preview = not post.is_live
    if preview and not can_write(request.user):
        raise Http404
    if not preview and not can_write(request.user):
        BlogPost.objects.filter(pk=post.pk).update(views=F('views') + 1)
    post.refresh_from_db(fields=['views', 'likes'])
    from saas_admin.services import landing_content
    response = render(request, 'blog/post.html', {
        'post': post, 'body': svc.render(post.body), 'preview': preview, 'related': svc.related(post),
        'share_url': request.build_absolute_uri(), 'home': landing_content(tenant),
        'liked': svc.has_liked(post, _visitor(request)),
    })
    return _remember_browser(request, response)


@require_POST
def like(request, slug):
    """Like a published post, or take the like back. Anyone reading the blog can like."""
    tenant = getattr(request, 'tenant', None)
    post = get_object_or_404(BlogPost, tenant=tenant, slug=slug)
    if not post.is_live:
        raise Http404
    visitor = _visitor(request)
    if visitor is None:
        import uuid
        token = uuid.uuid4().hex
        request.COOKIES[VISITOR_COOKIE] = token
        visitor = f'v{token}'
    from security.services import client_ip
    try:
        liked, likes = svc.toggle_like(post, visitor, client_ip(request) or '')
    except svc.BlogError as problem:
        return JsonResponse({'ok': False, 'message': str(problem)}, status=429)
    response = JsonResponse({'ok': True, 'liked': liked, 'likes': likes})
    if not request.user.is_authenticated:                 # keep this browser's token for next time
        response.set_cookie(VISITOR_COOKIE, visitor[1:], max_age=365 * 24 * 3600, samesite='Lax',
                            secure=request.is_secure(), httponly=True)
    return response


# ── Inside the portal: staff, parents and students read and like ──────────────

def _filtered(request, tenant):
    q, category = request.GET.get('q', '').strip()[:80], request.GET.get('category', '').strip()[:40]
    posts = svc.live(tenant)
    if category:
        posts = posts.filter(category__iexact=category)
    if q:
        for word in q.split()[:6]:
            posts = posts.filter(Q(title__icontains=word) | Q(excerpt__icontains=word) | Q(body__icontains=word))
    return posts, q, category


@login_required
@ensure_csrf_cookie
def feed(request):
    """The school blog inside everyone's dashboard, with likes. Only administrators write."""
    tenant = request.tenant
    posts, q, category = _filtered(request, tenant)
    page = Paginator(posts, svc.PER_PAGE).get_page(request.GET.get('page'))
    featured = None
    if page.number == 1 and not q and not category:
        featured = svc.live(tenant).filter(featured=True).first() or (page.object_list[0] if page.object_list else None)
    items = [p for p in page.object_list if p != featured]
    liked = svc.liked_ids([featured, *items] if featured else items, _visitor(request))
    return render(request, 'blog/feed.html', {
        'page': page, 'items': items, 'featured': featured, 'q': q, 'category': category,
        'categories': svc.categories(tenant), 'liked': liked, 'can_write': can_write(request.user),
    })


@login_required
@ensure_csrf_cookie
def read(request, slug):
    tenant = request.tenant
    post = get_object_or_404(BlogPost, tenant=tenant, slug=slug)
    writer = can_write(request.user)
    if not post.is_live and not writer:
        raise Http404
    if post.is_live and not writer:
        BlogPost.objects.filter(pk=post.pk).update(views=F('views') + 1)
    post.refresh_from_db(fields=['views', 'likes'])
    return render(request, 'blog/read.html', {
        'post': post, 'body': svc.render(post.body), 'related': svc.related(post),
        'liked': {post.pk} if svc.has_liked(post, _visitor(request)) else set(), 'can_write': writer,
        'share_url': request.build_absolute_uri(f'/blog/{post.slug}/'),
    })


# ── Administrators ───────────────────────────────────────────────────────────

@login_required
def manage(request):
    if not can_write(request.user):
        return _deny(request)
    posts = BlogPost.objects.filter(tenant=request.tenant).select_related('author')
    q, status = request.GET.get('q', '').strip()[:80], request.GET.get('status', '')
    if q:
        posts = posts.filter(Q(title__icontains=q) | Q(category__icontains=q))
    if status == 'draft':
        posts = posts.filter(status=BlogPost.DRAFT)
    elif status == 'published':
        posts = posts.filter(status=BlogPost.PUBLISHED)
    all_posts = BlogPost.objects.filter(tenant=request.tenant)
    return render(request, 'blog/manage.html', {
        'posts': posts, 'q': q, 'status': status,
        'counts': {'all': all_posts.count(), 'published': all_posts.filter(status=BlogPost.PUBLISHED).count(),
                   'draft': all_posts.filter(status=BlogPost.DRAFT).count()},
    })


@login_required
def edit(request, pk=None):
    if not can_write(request.user):
        return _deny(request)
    post = get_object_or_404(BlogPost, tenant=request.tenant, pk=pk) if pk else None
    if request.method == 'POST':
        publish = request.POST.get('do') == 'publish'
        try:
            post = svc.save_post(request.tenant, request.POST, request.FILES, request.user, post, publish=publish)
        except svc.BlogError as problem:
            messages.error(request, str(problem))
            return render(request, 'blog/edit.html', {'post': post, 'data': request.POST,
                                                      'categories': svc.categories(request.tenant)})
        if post.is_live:
            messages.success(request, f'"{post.title}" is published on the school blog.')
        elif post.is_scheduled:
            messages.success(request, f'"{post.title}" will be published on '
                                      f'{post.published_at:%-d %B %Y at %-I:%M %p}.')
        else:
            messages.success(request, f'"{post.title}" is saved as a draft. Only administrators can see it.')
        return redirect('blog:edit', pk=post.pk)
    return render(request, 'blog/edit.html', {'post': post, 'data': None,
                                              'categories': svc.categories(request.tenant)})


@login_required
@require_POST
def preview(request):
    if not can_write(request.user):
        return JsonResponse({'ok': False}, status=403)
    return JsonResponse({'ok': True, 'html': str(svc.render(request.POST.get('body', '')))})


@login_required
@require_POST
def delete(request, pk):
    if not can_write(request.user):
        return _deny(request)
    post = get_object_or_404(BlogPost, tenant=request.tenant, pk=pk)
    title = post.title
    svc.delete_post(post)
    messages.success(request, f'"{title}" was deleted.')
    return redirect('blog:manage')
