from django.contrib.auth.decorators import login_required, user_passes_test
from django.shortcuts import get_object_or_404, render, redirect
from django.urls import reverse
from django.utils import timezone
from django.contrib import messages
from django.db.models import Q, Count
from .models import Announcement
from .forms import AnnouncementForm
# Users app
from users.models import (
    User,
    Student,
    Class,
    Attendance,
    ClassSubject,
    Subject,
    StudentSubject,

    TERM_OPTIONS,
    STATUS_OPTIONS,
)





def is_staff(user):
    return user.is_staff



"""
@login_required
def student_announcements(request):
    student = request.user.student_profile

    announcements = Announcement.objects.filter(
        published=True
    ).filter(
        models.Q(audience='students') | models.Q(audience='both')
    ).filter(
        models.Q(school_class=student.current_class) | models.Q(school_class__isnull=True)
    )

    return render(request, 'students/announcements.html', {
        'announcements': announcements
    })
"""



from django.contrib.auth.decorators import login_required, user_passes_test
from django.shortcuts import render, redirect
from django.utils import timezone
from django.contrib import messages

from .models import Announcement, AnnouncementRead, AnnouncementReaction
from .forms import AnnouncementForm


def is_staff(user):
    """School staff and administrators. (Django's is_staff alone only lets in the developer's account, so school
    administrators and staff were sent back to their dashboard from the Announcements link.)"""
    return bool(user.is_superuser or user.is_staff or getattr(user, 'is_staff_user', False))


@login_required
def announcement_list(request):
    """One page for everyone. People who may post get the quick composer and every announcement with its reach
    and reads; parents, students and staff see the announcements meant for them, newest first, new ones marked."""
    import json

    from . import services as svc
    t = request.tenant
    svc.release_due(t)
    poster = svc.can_post(request.user, t)
    if svc.role_of(request.user, t) is None and not poster:
        messages.error(request, 'Announcements are for staff, parents and students.')
        return redirect('dashboard:router')

    if request.method == 'POST' and poster:
        return _manage(request)

    tab = request.GET.get('tab') or 'all'
    if poster and tab == 'drafts':
        anns = list(Announcement.objects.filter(tenant=t, published=False).order_by('scheduled_for', '-created_at'))
    else:
        anns = list(svc.visible(request.user, t, include_all=poster))
    seen = svc.read_ids(request.user, [a.pk for a in anns])
    if tab == 'unread':
        anns = [a for a in anns if a.pk not in seen]
    for a in anns:
        a.is_new = a.published and a.pk not in seen
        a.label = svc.audience_label(a)
    likes, mine = svc.like_counts(anns, request.user)
    reads = svc.read_counts(anns) if poster else {}
    for a in anns:
        a.like_count, a.liked, a.read_count = likes.get(a.pk, 0), a.pk in mine, reads.get(a.pk, 0)
    svc.mark_read(request.user, [a for a in anns if a.published], tenant=t)     # opening the list counts as reading

    edit = None
    if poster and request.GET.get('edit'):
        edit = Announcement.objects.filter(tenant=t, pk=request.GET.get('edit')).first()
        if edit:
            edit.class_ids = svc.class_ids(edit)
    from users.models import Class
    ctx = {'anns': anns, 'tab': tab, 'poster': poster, 'edit': edit,
           'unread_count': sum(1 for a in anns if a.is_new)}
    if poster:
        ctx.update(classes=Class.objects.filter(tenant=t).order_by('name'), starters=svc.STARTERS,
                   reach_json=json.dumps(svc.reach(t)),
                   drafts=Announcement.objects.filter(tenant=t, published=False).count(),
                   audiences=Announcement.AUDIENCES, priorities=Announcement.PRIORITIES)
    return render(request, 'announcements/feed.html', ctx)


def _manage(request):
    from . import services as svc
    t, action = request.tenant, request.POST.get('action') or 'send'
    ann = None
    if request.POST.get('id'):
        ann = get_object_or_404(Announcement, pk=request.POST.get('id'), tenant=t)
    if action in ('send', 'draft'):
        try:
            ann, sent = svc.save(t, request.user, request.POST, request.FILES, ann=ann)
        except svc.AnnouncementError as problem:
            messages.error(request, str(problem))
            return redirect(request.get_full_path())
        if sent:
            extra = ' Parents are getting it by ' + {'BOTH': 'SMS and email', 'SMS': 'SMS', 'EMAIL': 'email'}[ann.notify_channel] \
                + ' too.' if ann.notify_parents else ''
            messages.success(request, f'"{ann.title}" is out: it is in the portal, the notification bell and the '
                                      f'school\'s phone app now.{extra}')
        elif ann.scheduled_for:
            messages.success(request, f'"{ann.title}" will go out on {timezone.localtime(ann.scheduled_for):%a %d %b at %I:%M %p}.')
        elif not ann.published:
            messages.success(request, f'"{ann.title}" is saved as a draft.')
        else:
            messages.success(request, f'"{ann.title}" is updated.')
        return redirect('announcements:announcement_list')
    if ann is None:
        return redirect('announcements:announcement_list')
    if action == 'publish' and not ann.published:
        svc.publish(ann)
        messages.success(request, f'"{ann.title}" is out now.')
    elif action == 'unpublish' and ann.published:
        Announcement.objects.filter(pk=ann.pk).update(published=False, pinned=False)
        messages.success(request, f'"{ann.title}" is hidden. Publish it again from Drafts if you need to.')
    elif action == 'pin':
        Announcement.objects.filter(pk=ann.pk).update(pinned=not ann.pinned)
        messages.success(request, f'"{ann.title}" is {"no longer pinned" if ann.pinned else "pinned to the top"}.')
    elif action == 'delete':
        title = ann.title
        ann.delete()
        messages.success(request, f'"{title}" is deleted.')
    svc.forget_badges(t)
    return redirect('announcements:announcement_list')


@login_required
def create_announcement(request):
    """The old form page: the quick composer on the Announcements page does it all now."""
    return redirect(reverse('announcements:announcement_list') + '#compose')



from django.http import JsonResponse
from django.contrib.auth.decorators import login_required
from .models import Announcement, AnnouncementReaction

@login_required
def mark_announcement_read(request, pk=None, announcement_id=None):
    if request.method == 'POST':
        announcement = get_object_or_404(Announcement, pk=pk or announcement_id)
        # Create or update reaction object
        reaction, created = AnnouncementReaction.objects.get_or_create(
            user=request.user,
            announcement=announcement
        )
        reaction.read = True
        reaction.save()
        return JsonResponse({'status': 'success'})
    return JsonResponse({'status': 'error'})



from django.shortcuts import get_object_or_404, render
from .models import Announcement



@login_required
def announcement_detail(request, pk):
    """One announcement in full (the link in the bell, emails and SMS). Opening it counts as reading it."""
    from . import services as svc
    announcement = get_object_or_404(Announcement, pk=pk, tenant=request.tenant)
    poster = svc.can_post(request.user, request.tenant)
    if not (announcement.published or poster) or not svc.can_see(request.user, request.tenant, announcement):
        messages.error(request, 'That announcement is not available.')
        return redirect('announcements:announcement_list')
    svc.mark_read(request.user, [announcement], tenant=request.tenant)
    likes, mine = svc.like_counts([announcement], request.user)
    translations = list(announcement.translations.filter(approved=True))
    chosen = next((t for t in translations if t.language == request.GET.get('lang')), None)
    return render(request, 'announcements/detail.html', {
        'announcement': announcement, 'label': svc.audience_label(announcement), 'poster': poster,
        'like_count': likes.get(announcement.pk, 0), 'user_liked': announcement.pk in mine,
        'reads': svc.read_counts([announcement]).get(announcement.pk, 0) if poster else 0,
        'translations': translations, 'chosen': chosen})



@login_required
def announcement_react(request, pk):
    """AJAX endpoint for liking/unliking announcements"""
    if request.method == "POST":
        announcement = get_object_or_404(Announcement, pk=pk)
        reaction, created = AnnouncementReaction.objects.get_or_create(
            announcement=announcement, user=request.user
        )
        # Toggle like
        reaction.liked = not reaction.liked
        reaction.save()
        return JsonResponse({"liked": reaction.liked, "total_likes": announcement.reactions.filter(liked=True).count()})
    return JsonResponse({"error": "Invalid request"}, status=400)

from django.http import JsonResponse
from django.contrib.auth.decorators import login_required
from .models import Announcement, AnnouncementReaction

@login_required
def announcement_like(request, pk):
    if request.method == 'POST':
        announcement = Announcement.objects.get(pk=pk)
        reaction, created = AnnouncementReaction.objects.get_or_create(
            announcement=announcement,
            user=request.user,
        )
        # Toggle like
        reaction.liked = not reaction.liked
        reaction.save()

        # Count total likes
        total_likes = announcement.reactions.filter(liked=True).count()

        return JsonResponse({
            'liked': reaction.liked,
            'total_likes': total_likes,
            'error': False
        })
    return JsonResponse({'error': True, 'message': 'Invalid request'})
