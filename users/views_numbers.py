"""
Admission numbers: the Generate button on the student forms, and the page that gives students
registered earlier a number in the school's format.
"""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import redirect, render

from . import admission_numbers as numbers
from .models import Class, Student


def _can(user):
    return user.is_superuser or (user.staff is not None and user.staff.role == 'ADMIN')


@login_required
def next_number(request):
    """The next free number in the school's format, for the Generate button (nothing is used up)."""
    if not _can(request.user):
        return JsonResponse({'ok': False}, status=403)
    school_class = Class.objects.filter(pk=request.GET.get('class') or 0).first()
    return JsonResponse({'ok': True, 'number': numbers.peek(request.tenant, school_class)})


@login_required
def admission_numbers(request):
    if not _can(request.user):
        messages.error(request, 'Only a school administrator can change admission numbers.')
        return redirect('dashboard:router')
    tenant = request.tenant
    pattern = numbers.format_pattern(tenant)
    show = request.GET.get('show', 'outside')
    students = list(Student.objects.filter(tenant=tenant).select_related('class_assigned', 'user')
                    .order_by('class_assigned__name', 'full_name'))
    for s in students:
        s.in_format = numbers.in_format(tenant, s.admission_number, pattern)
    outside = sum(1 for s in students if not s.in_format)

    if request.method == 'POST' and request.POST.get('scope') == 'all':
        try:
            done = numbers.renumber_all(tenant, by=request.user, request=request)
        except numbers.NumberError as problem:
            messages.error(request, str(problem))
            back = request.POST.get('next') or ''
            return redirect(back if back.startswith('/') and not back.startswith('//') else 'users:admission_numbers')
        messages.success(request, f'All {len(done)} students now have new admission numbers, from {done[0][2]} to '
                                  f'{done[-1][2]}. Give each family its new number: passwords have not changed.')
        return render(request, 'students/admission_numbers_done.html', {'done': done})

    if request.method == 'POST':
        picked = [s for s in students if str(s.pk) in set(request.POST.getlist('pick'))]
        if not picked:
            messages.error(request, 'Tick the students to give new numbers to.')
            return redirect(request.get_full_path())
        done = numbers.renumber(tenant, picked, by=request.user, request=request)
        messages.success(request, f'{len(done)} student{"s" if len(done) != 1 else ""} now have numbers in the '
                                  f'school\'s format. Give each family its new number: passwords have not changed.')
        return render(request, 'students/admission_numbers_done.html', {'done': done})

    shown = students if show == 'all' else [s for s in students if not s.in_format]
    return render(request, 'students/admission_numbers.html', {
        'students': shown, 'total': len(students), 'outside': outside, 'show': show,
        'example': numbers.peek(tenant),
    })
