"""
Report PDFs: teachers upload a learner's PDF report for a term and choose whether to send it to the family;
parents open the ones sent to them (see results/report_pdfs.py).
"""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render

from academics.models import Term
from academics.utils import get_active_term
from users.models import ENROLLED_STATUSES, Class, Student

from . import report_pdfs as rp
from .models import ReportDocument


def _classes_for(user):
    """The classes this person may send reports for, or None when they may not use the page."""
    from .views import _report_classes
    own = _report_classes(user)
    classes = Class.objects.all().order_by('name')
    if own is None:
        return classes
    return classes.filter(pk__in=own) if own else None


@login_required
def report_pdfs(request):
    classes = _classes_for(request.user)
    if classes is None:
        messages.error(request, 'No class is assigned to you yet. Ask the administrator to assign your classes in '
                                'Subject Assignment or make you a form teacher.')
        return redirect('dashboard:router')
    terms = Term.objects.select_related('session').order_by('-session__name', 'start_date')
    class_id = request.POST.get('class') or request.GET.get('class') or ''
    term_id = request.POST.get('term') or request.GET.get('term') or ''
    school_class = classes.filter(pk=class_id).first() if str(class_id).isdigit() else None
    term = (terms.filter(pk=term_id).first() if str(term_id).isdigit() else None) or get_active_term()
    if school_class is None and classes.count() == 1:
        school_class = classes.first()
    here = f'{request.path}?class={school_class.pk if school_class else ""}&term={term.pk if term else ""}'

    students = (list(Student.objects.filter(class_assigned=school_class, status__in=ENROLLED_STATUSES)
                     .order_by('full_name')) if school_class and term else [])
    by_id = {s.pk: s for s in students}

    if request.method == 'POST' and school_class and term:
        action = request.POST.get('action')
        send = request.POST.get('send') == '1'
        title = (request.POST.get('title') or '').strip()
        if action == 'upload_many':
            done, unmatched, problems = 0, [], []
            for f in request.FILES.getlist('files'):
                learner = rp.match(f.name, students)
                if learner is None:
                    unmatched.append(f.name)
                    continue
                try:
                    rp.save(learner, term, f, request.user, title, send)
                    done += 1
                except rp.ReportPdfError as problem:
                    problems.append(str(problem))
            if done:
                messages.success(request, f'{done} report{"s" if done != 1 else ""} uploaded'
                                          + (' and sent to the families.' if send else ". They are not sent yet."))
            if unmatched:
                messages.warning(request, 'No learner in this class matched: ' + ', '.join(unmatched[:8])
                                 + ('…' if len(unmatched) > 8 else '') + '. Upload those one by one on the learner\'s row.')
            for p in problems[:5]:
                messages.error(request, p)
        elif action == 'upload_one':
            learner = by_id.get(int(request.POST.get('student') or 0)) if str(request.POST.get('student') or '').isdigit() else None
            if learner is None:
                messages.error(request, 'Choose a learner in this class.')
            else:
                try:
                    rp.save(learner, term, request.FILES.get('file'), request.user, title, send)
                    messages.success(request, f"{learner.full_name.title()}'s report is uploaded"
                                              + (' and sent.' if send else '. It is not sent yet.'))
                except rp.ReportPdfError as problem:
                    messages.error(request, str(problem))
        elif action in ('send', 'take_back', 'remove'):
            doc = ReportDocument.objects.filter(pk=request.POST.get('doc') or 0, term=term,
                                                student__in=students).select_related('student', 'term').first()
            if doc is None:
                messages.error(request, 'That report was not found.')
            elif action == 'send':
                rp.send_to_family(doc, request.user)
                messages.success(request, f"{doc.student.full_name.title()}'s report is sent to the family.")
            elif action == 'take_back':
                rp.take_back(doc)
                messages.info(request, f"{doc.student.full_name.title()}'s report is no longer shown to the family.")
            else:
                rp.remove(doc)
                messages.info(request, 'The report is removed.')
        elif action == 'send_all':
            docs = list(ReportDocument.objects.filter(term=term, student__in=students, sent=False)
                        .select_related('student', 'term'))
            for doc in docs:
                rp.send_to_family(doc, request.user)
            messages.success(request, f'{len(docs)} report{"s" if len(docs) != 1 else ""} sent to the families.')
        return redirect(here)

    docs = {d.student_id: d for d in ReportDocument.objects.filter(term=term, student__in=students)} if students else {}
    rows = [{'student': s, 'doc': docs.get(s.pk)} for s in students]
    return render(request, 'results/report_pdfs.html', {
        'classes': classes, 'terms': terms, 'school_class': school_class, 'term': term, 'rows': rows,
        'uploaded': len(docs), 'sent': sum(1 for d in docs.values() if d.sent),
        'unsent': sum(1 for d in docs.values() if not d.sent)})


@login_required
def report_pdf_file(request, pk):
    """Open (or with ?download=1, save) a report: families only once it is sent; staff for their own classes."""
    doc = get_object_or_404(ReportDocument.objects.select_related('student'), pk=pk)
    user = request.user
    allowed = False
    if getattr(user, 'is_parent', False):
        from users.views_achievements import _parent_children
        allowed = doc.sent and _parent_children(request).filter(pk=doc.student_id).exists()
    elif getattr(user, 'student', None) is not None:
        allowed = doc.sent and user.student.pk == doc.student_id
    else:
        classes = _classes_for(user)
        allowed = classes is not None and classes.filter(pk=doc.student.class_assigned_id).exists()
    if not allowed or not doc.file:
        raise Http404
    try:
        handle = doc.file.open('rb')
    except (FileNotFoundError, OSError):
        raise Http404
    name = f'{doc.student.full_name.title()} - {doc.title}.pdf'.replace('/', '-')
    return FileResponse(handle, as_attachment=bool(request.GET.get('download')), filename=name,
                        content_type='application/pdf')
