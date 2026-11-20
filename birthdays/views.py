"""Birthdays: the staff board (today, belated, coming up) and each person's wish wall."""
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from users.models import Class

from . import services as svc
from .models import Wish


def _wished(user, year_people):
    """{('staff', id), ('student', id)} the user has already wished for these birthdays."""
    out = set()
    for w in Wish.objects.filter(author=user).values('staff_id', 'student_id', 'year'):
        out.add(('staff', w['staff_id'], w['year']) if w['staff_id'] else ('student', w['student_id'], w['year']))
    return {(k, i) for k, i, y in out if (k, i, y) in year_people}


@login_required
def board(request):
    if not svc.can_wish(request.user):
        messages.error(request, 'The birthdays page is for staff.')
        return redirect('dashboard:router')
    t, today = request.tenant, timezone.localdate()
    svc.announce(t, today)
    who = request.GET.get('who', 'all')
    class_id = request.GET.get('class') or ''
    kinds = {'staff': ('staff',), 'students': ('student',)}.get(who, ('staff', 'student'))
    class_ids = None
    if who == 'mine':
        class_ids = svc.my_classes(request.user) or set()
    if class_id.isdigit():
        class_ids = {int(class_id)}
        kinds = ('student',)
    today_list = svc.people_between(t, today, today, kinds, class_ids)
    belated = svc.people_between(t, today - timedelta(days=svc.BELATED_DAYS), today - timedelta(days=1), kinds, class_ids)
    upcoming = svc.people_between(t, today + timedelta(days=1), today + timedelta(days=30), kinds, class_ids)
    keys = {(p['kind'], p['id'], p['day'].year) for p in today_list + belated}
    wished = _wished(request.user, keys)
    counts = {}
    for p in today_list + belated:
        flt = {'staff_id': p['id']} if p['kind'] == 'staff' else {'student_id': p['id']}
        counts[(p['kind'], p['id'])] = Wish.objects.filter(year=p['day'].year, **flt).count()
    for p in today_list + belated + upcoming:
        p['self'] = p['user_id'] == request.user.pk
    for p in today_list + belated:
        p['wished'] = (p['kind'], p['id']) in wished
        p['wishes'] = counts.get((p['kind'], p['id']), 0)
    my_dob = svc.staff_dob(request.user.staff) if getattr(request.user, 'staff', None) else None
    return render(request, 'birthdays/board.html', {
        'today': today, 'today_list': today_list, 'belated': belated, 'upcoming': upcoming, 'who': who,
        'class_id': class_id, 'classes': Class.objects.order_by('name'), 'stickers': Wish.STICKERS,
        'suggestions': svc.SUGGESTIONS, 'has_dob': bool(my_dob) or getattr(request.user, 'staff', None) is None})


@login_required
def wall(request, kind, pk):
    person = svc.person_of(kind, pk)
    if person is None or not svc.can_view(request.user, kind, person):
        raise Http404
    today = timezone.localdate()
    if request.method == 'POST':
        try:
            if request.POST.get('action') == 'delete':
                svc.delete_wish(request.user, get_object_or_404(Wish, pk=request.POST.get('id')))
                messages.success(request, 'Your wish was removed.')
            else:
                _w, created = svc.wish(request.user, kind, person, request.POST.get('message'), request.POST.get('sticker'))
                messages.success(request, 'Your birthday wish was sent. 🎉' if created else 'Your wish was updated.')
        except svc.WishError as problem:
            messages.error(request, str(problem))
        nxt = request.POST.get('next')
        return redirect(nxt if nxt and nxt.startswith('/') else svc.wall_url(kind, person))
    dob = svc.dob_of(kind, person)
    current = svc.current_birthday(kind, person, today)
    if current:
        year = current.year
    elif dob:
        this_year = svc.birthday_in(dob, today.year)
        year = today.year if this_year <= today else today.year - 1   # the most recent birthday
    else:
        year = today.year
    wishes = list(svc.wishes_for(kind, person, year))
    mine = next((w for w in wishes if w.author_id == request.user.pk), None)
    is_self = (kind == 'staff' and person.user_id == request.user.pk) or \
        (kind == 'student' and person.user_id == request.user.pk)
    return render(request, 'birthdays/wall.html', {
        'kind': kind, 'person': person, 'wishes': wishes, 'mine': mine, 'year': year, 'current': current,
        'is_today': current == today, 'can_wish': svc.can_wish(request.user) and current and not
        (kind == 'staff' and is_self), 'is_self': is_self, 'stickers': Wish.STICKERS, 'suggestions': svc.SUGGESTIONS,
        'age': (current.year - dob.year) if (kind == 'student' and current and dob) else None,
        'next_birthday': svc.birthday_in(dob, today.year if svc.birthday_in(dob, today.year) >= today else today.year + 1)
        if dob and not current else None,
        'photo': (person.user.avatar_url if kind == 'staff' and person.user_id else
                  (person.passport.url if kind == 'student' and person.passport else '')),
        'sub': person.get_role_display() if kind == 'staff' else
        (person.class_assigned.name if person.class_assigned_id else '')})
