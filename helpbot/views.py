"""
Ask Me: the chat behind the floating button on every page, and the administrators' page of what people ask (with
the school's own answers).
"""
import json
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.db.models import Count, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from users.views_profile import can_manage

from . import engine
from .models import HelpAnswer, HelpQuestion

LIMIT, WINDOW = 40, 600          # questions per person per 10 minutes


def _body(request):
    try:
        return json.loads(request.body or b'{}')
    except ValueError:
        return {}


def _too_many(request):
    key = f'askme:{request.tenant.pk}:{request.user.pk}'
    n = cache.get(key, 0)
    if n >= LIMIT:
        return True
    cache.set(key, n + 1, WINDOW)
    return False


def _log(request, data, question, page):
    _, label = engine.who_is(request)
    outcome = {'no_access': HelpQuestion.NO_ACCESS, 'unknown': HelpQuestion.UNKNOWN}.get(data['status'],
                                                                                        HelpQuestion.ANSWERED)
    q = HelpQuestion.objects.create(tenant=request.tenant, user=request.user, role=label[:40], question=question[:500],
                                    page=page[:255], outcome=outcome, guide=(data.get('guide') or '')[:60],
                                    source=data.get('source', '')[:10], answer=data.get('text', '')[:4000])
    return q.pk


@login_required
def start(request):
    """What Ask Me opens with: a hello, the questions to suggest for this person, and help for this page."""
    tokens, label = engine.who_is(request)
    first = (request.user.first_name or getattr(request.user, 'display_name', '') or '').split(' ')[0].title()
    return JsonResponse({'ok': True, 'name': first, 'role': label, 'suggestions': engine.suggestions(request, (), 5),
                         'ai': engine._ai_ready(request.tenant), 'insights': can_manage(request.user)})


@login_required
@require_POST
def ask(request):
    data = _body(request)
    question = str(data.get('question') or '').strip()
    page = str(data.get('page') or '')[:255]
    if not question and not data.get('page_help'):
        return JsonResponse({'ok': False, 'message': 'Type your question.'}, status=400)
    if _too_many(request):
        return JsonResponse({'ok': False, 'message': 'You have asked a lot of questions in a short time — please wait '
                                                     'a few minutes and try again.'}, status=429)
    history = [h for h in (data.get('history') or []) if isinstance(h, dict)][-3:]
    if data.get('page_help'):
        reply = engine.page_help(request, page)
        question = 'Help with this page'
    else:
        reply = engine.answer(request, question, page=page, history=history)
    reply['id'] = _log(request, reply, question, page)
    reply['ok'] = True
    return JsonResponse(reply)


@login_required
@require_POST
def feedback(request, pk):
    q = get_object_or_404(HelpQuestion, pk=pk, user=request.user)
    value = _body(request).get('helpful')
    q.helpful = None if value is None else bool(value)
    q.save(update_fields=['helpful'])
    return JsonResponse({'ok': True})


@login_required
def insights(request):
    """What people ask Ask Me: what it could not answer, who asked for things they have no access to, thumbs down —
    and the school's own answers."""
    if not can_manage(request.user):
        messages.error(request, 'Only administrators can see what people ask.')
        return redirect('dashboard:router')
    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'save':
            obj = HelpAnswer.objects.filter(tenant=request.tenant, pk=request.POST.get('pk') or 0).first() or \
                HelpAnswer(tenant=request.tenant, created_by=request.user)
            obj.question = request.POST.get('question', '').strip()[:200]
            obj.other_ways = request.POST.get('other_ways', '').strip()
            obj.answer = request.POST.get('answer', '').strip()
            obj.audience = request.POST.get('audience') if request.POST.get('audience') in dict(HelpAnswer.AUDIENCES) \
                else HelpAnswer.EVERYONE
            obj.active = request.POST.get('active', '1') == '1'
            if not obj.question or not obj.answer:
                messages.error(request, 'Give the question and the answer.')
            else:
                obj.save()
                messages.success(request, f'Saved. Ask Me now answers “{obj.question}”.')
        elif action == 'delete':
            HelpAnswer.objects.filter(tenant=request.tenant, pk=request.POST.get('pk')).delete()
            messages.success(request, 'Answer deleted.')
        return redirect('helpbot:insights')
    try:
        days = max(1, min(365, int(request.GET.get('days') or 30)))
    except ValueError:
        days = 30
    since = timezone.now() - timedelta(days=days)
    qs = HelpQuestion.objects.filter(tenant=request.tenant, created_at__gte=since)
    totals = qs.aggregate(n=Count('id'), answered=Count('id', filter=Q(outcome=HelpQuestion.ANSWERED)),
                          refused=Count('id', filter=Q(outcome=HelpQuestion.NO_ACCESS)),
                          unknown=Count('id', filter=Q(outcome=HelpQuestion.UNKNOWN)),
                          up=Count('id', filter=Q(helpful=True)), down=Count('id', filter=Q(helpful=False)),
                          people=Count('user', distinct=True), ai=Count('id', filter=Q(source='ai')))
    rated = totals['up'] + totals['down']
    totals['rate'] = round(100 * totals['answered'] / totals['n']) if totals['n'] else None
    totals['liked'] = round(100 * totals['up'] / rated) if rated else None
    edit = HelpAnswer.objects.filter(tenant=request.tenant, pk=request.GET.get('edit') or 0).first()
    return render(request, 'helpbot/insights.html', {
        'days': days, 't': totals,
        'top': qs.values('guide').exclude(guide='').annotate(n=Count('id')).order_by('-n')[:10],
        'by_role': qs.values('role').annotate(n=Count('id')).order_by('-n')[:8],
        'unknown': qs.filter(outcome=HelpQuestion.UNKNOWN).select_related('user')[:25],
        'refused': qs.filter(outcome=HelpQuestion.NO_ACCESS).select_related('user')[:25],
        'down': qs.filter(helpful=False).select_related('user')[:15],
        'answers': HelpAnswer.objects.filter(tenant=request.tenant), 'edit': edit,
        'prefill': request.GET.get('q', '')[:200], 'audiences': HelpAnswer.AUDIENCES,
        'titles': {g.id: g.title for g in engine.GUIDES},
    })
