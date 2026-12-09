"""
Class timetables as PDFs: Quality Assurance (or the office) uploads one per class; the class's teachers, its
learners and their parents open it from "Class Timetable".
"""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.files.base import ContentFile
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from users.models import Class, StaffSubjectClass

from .models import ClassTimetablePDF


def may_upload(user):
    """Quality Assurance, administrators and the proprietor."""
    from quality.kpi import may_edit
    return may_edit(user)


def is_staff_member(user):
    """Any member of staff (teachers included): they may open every class's timetable."""
    return bool(getattr(user, 'is_superuser', False) or getattr(user, 'is_staff_user', False)
                or getattr(user, 'staff', None) is not None)


def viewer_classes(request):
    """{class id: why} — the classes whose timetable this person may open."""
    user = request.user
    out = {}
    student = getattr(user, 'student', None) if getattr(user, 'is_student', False) else None
    if student is not None:
        from users.enrolments import group
        for rec in group(student) or [student]:
            if rec.class_assigned_id:
                out[rec.class_assigned_id] = rec.full_name
    if getattr(user, 'is_parent', False):
        from users.views_achievements import _parent_children
        for child in _parent_children(request):
            if child.class_assigned_id:
                out.setdefault(child.class_assigned_id, child.full_name)
    staff = getattr(user, 'staff', None)
    if staff is not None:
        for cid in StaffSubjectClass.objects.filter(staff=staff).values_list('school_class_id', flat=True):
            out.setdefault(cid, 'you teach')
        for cid in Class.objects.filter(form_teachers=staff).values_list('pk', flat=True):
            out[cid] = 'form class'
    return out


@login_required
def manage(request):
    if not may_upload(request.user):
        messages.error(request, 'Only Quality Assurance and the school office upload class timetables.')
        return redirect('timetable:class_pdfs')
    if request.method == 'POST':
        f = request.FILES.get('pdf')
        ids = request.POST.getlist('classes')
        if not f or not ids:
            messages.error(request, 'Choose the PDF and tick the class or classes it is for.')
            return redirect(request.get_full_path())
        from users.records import RecordError, check_upload
        try:
            if check_upload(f) != '.pdf':
                raise RecordError('Upload the timetable as a PDF.')
        except RecordError as problem:
            messages.error(request, str(problem))
            return redirect(request.get_full_path())
        data = f.read()
        title = (request.POST.get('title') or '').strip()[:120] or 'Class timetable'
        done = []
        for cls in Class.objects.filter(pk__in=ids):
            row, _ = ClassTimetablePDF.objects.get_or_create(school_class=cls, defaults={'tenant': request.tenant})
            if row.file:
                row.file.delete(save=False)
            row.file.save(f'{cls.pk}.pdf', ContentFile(data), save=False)
            row.title, row.original_name, row.size, row.uploaded_by = title, f.name[:200], len(data), request.user
            row.save()
            done.append(cls.name)
        messages.success(request, f'Timetable uploaded for {len(done)} class{"es" if len(done) != 1 else ""}: '
                                  + ', '.join(done[:8]) + ('…' if len(done) > 8 else '') + '. Their teachers, '
                                  'learners and parents can open it now.')
        return redirect(request.get_full_path())
    q = ' '.join((request.GET.get('q') or '').split())[:60]
    classes = Class.objects.order_by('name')
    if q:
        classes = classes.filter(name__icontains=q)
    have = {p.school_class_id: p for p in ClassTimetablePDF.objects.select_related('uploaded_by')}
    rows = [{'cls': c, 'pdf': have.get(c.pk)} for c in classes]
    return render(request, 'timetable/class_pdfs_manage.html', {
        'rows': rows, 'q': q, 'count': len(have), 'total': Class.objects.count()})


@login_required
@require_POST
def remove(request, pk):
    if not may_upload(request.user):
        raise Http404
    row = get_object_or_404(ClassTimetablePDF, pk=pk)
    name = row.school_class.name
    row.file.delete(save=False)
    row.delete()
    messages.success(request, f'Timetable removed for {name}.')
    return redirect(request.POST.get('next') or 'timetable:class_pdfs_manage')


@login_required
def mine(request):
    """The class timetables this person may open: a learner's or parent's own classes; for staff every class
    timetable the school has published, their own classes first."""
    if may_upload(request.user) and not request.GET.get('mine'):
        return redirect('timetable:class_pdfs_manage')
    allowed = viewer_classes(request)
    staff = is_staff_member(request.user)
    pdfs = {p.school_class_id: p for p in (ClassTimetablePDF.objects.all() if staff
                                           else ClassTimetablePDF.objects.filter(school_class_id__in=allowed))
            .select_related('school_class')}
    ids = set(allowed) | (set(pdfs) if staff else set())
    names = dict(Class.objects.filter(pk__in=ids).values_list('pk', 'name'))
    rows = [{'cls_name': names[cid], 'cls_id': cid, 'who': allowed.get(cid, ''), 'mine': cid in allowed,
             'pdf': pdfs.get(cid)} for cid in ids if cid in names]
    rows.sort(key=lambda r: (not r['mine'], r['cls_name']))
    q = ' '.join((request.GET.get('q') or '').split())[:60]
    if q:
        rows = [r for r in rows if q.lower() in r['cls_name'].lower()]
    return render(request, 'timetable/class_pdfs_mine.html', {'rows': rows, 'staff': staff, 'q': q,
                                                               'published': sum(1 for r in rows if r['pdf'])})


@login_required
def file(request, pk):
    row = get_object_or_404(ClassTimetablePDF, pk=pk)
    if not (may_upload(request.user) or is_staff_member(request.user)
            or row.school_class_id in viewer_classes(request)):
        raise Http404
    try:
        handle = row.file.open('rb')
    except (FileNotFoundError, OSError):
        raise Http404
    name = f'{row.school_class.name} timetable.pdf'
    return FileResponse(handle, as_attachment=bool(request.GET.get('download')), filename=name,
                        content_type='application/pdf')
