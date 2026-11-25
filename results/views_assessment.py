"""
results/views_assessment.py
───────────────────────────
The school's continuous-assessment structure.
"""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render

from academics.utils import get_active_term
from users.views_profile import can_manage

from . import assessment
from .models import AssessmentScheme


@login_required
def assessment_settings(request):
    if not can_manage(request.user):
        messages.error(request, 'Only administrators can change the assessment structure.')
        return redirect('dashboard:router')
    term = get_active_term()
    scheme = AssessmentScheme.for_tenant(request.tenant)
    posted = None
    clear_offer = []
    if request.method == 'POST' and request.POST.get('action') == 'exam_only':
        on, off, refused = assessment.set_exam_only(request.tenant, request.POST.getlist('exam_only'), term)
        if on:
            messages.success(request, 'Exam only (out of 100) now: ' + ', '.join(c.name for c in on) + '.')
        if off:
            messages.success(request, f'Back to the school\'s CA structure: ' + ', '.join(c.name for c in off) + '.')
        for cls, why in refused:
            messages.error(request, f'{cls.name} was not switched: {why}. Clear or correct those scores in score '
                                    'entry first.')
        if not (on or off or refused):
            messages.info(request, 'Nothing changed.')
        # Shown again right above the switches, where the person pressed Save
        request.session['exam_only_result'] = {
            'on': [c.name for c in on], 'off': [c.name for c in off],
            'refused': [[c.name, why] for c, why in refused], 'none': not (on or off or refused)}
        return redirect(f"{request.path}#exam-only")
    if request.method == 'POST':
        try:
            kept = {}
            if request.POST.get('preset') in assessment.PRESETS:
                structure = assessment.PRESETS[request.POST['preset']][1]
            else:
                structure = assessment.parse_form(request.POST, kept)
            posted = {k: (label, top or kept.get(k, 0), bool(top)) for k, (label, top) in structure.items()}
            if request.POST.get('clear_marks') == '1':
                _, changed = assessment.clear_and_save(request.tenant, structure, term, kept, by=request.user,
                                                       request=request)
                messages.success(request, f'Marks cleared in {changed} result{"s" if changed != 1 else ""} and the '
                                          'assessment structure saved. Totals and grades were worked out again.')
                return redirect('results:assessment')
            assessment.save(request.tenant, structure, term, kept)
            messages.success(request, 'Assessment structure saved. Score entry and report cards now use it.')
            return redirect('results:assessment')
        except assessment.AssessmentError as problem:
            messages.error(request, str(problem))
            if posted and request.POST.get('clear_marks') != '1':
                structure = {k: (v[0], v[1] if v[2] else 0) for k, v in posted.items()}
                clear_offer = assessment.clearable(request.tenant, term, structure)
    rows = []
    for key in AssessmentScheme.COLUMNS:
        if posted:
            label, top, on = posted[key]
        else:
            label, top = getattr(scheme, f'{key}_label'), getattr(scheme, f'{key}_max')
            on = bool(top)
            if not on:                                  # Off: show the remembered marks, ready to switch back On
                top = getattr(scheme, f'{key}_kept') or 0
        rows.append({'key': key, 'label': label, 'max': top, 'on': on or key == 'exam',
                     'name': {'ca1': 'CA column 1', 'ca2': 'CA column 2', 'ca3': 'CA column 3',
                              'essay': 'Extra paper (theory, essay or practical)',
                              'exam': 'Examination'}[key]})
    from users.models import Class
    classes = list(Class.objects.filter(tenant=request.tenant).order_by('name'))
    return render(request, 'results/assessment.html', {
        'classes': classes, 'exam_only_count': sum(1 for c in classes if c.exam_only),
        'exam_only_result': request.session.pop('exam_only_result', None),
        'scheme': scheme, 'rows': rows, 'presets': assessment.PRESETS, 'term': term, 'clear_offer': clear_offer,
        'saved': scheme.pk is not None,
    })
