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
    if request.method == 'POST':
        try:
            kept = {}
            if request.POST.get('preset') in assessment.PRESETS:
                structure = assessment.PRESETS[request.POST['preset']][1]
            else:
                structure = assessment.parse_form(request.POST, kept)
            posted = {k: (label, top or kept.get(k, 0), bool(top)) for k, (label, top) in structure.items()}
            assessment.save(request.tenant, structure, term, kept)
            messages.success(request, 'Assessment structure saved. Score entry and report cards now use it.')
            return redirect('results:assessment')
        except assessment.AssessmentError as problem:
            messages.error(request, str(problem))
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
    return render(request, 'results/assessment.html', {
        'scheme': scheme, 'rows': rows, 'presets': assessment.PRESETS, 'term': term,
        'saved': scheme.pk is not None,
    })
