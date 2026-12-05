"""
Report sheets of a bilingual section (Darunnoor Islamiyya, Darunnoor College) print every heading in English
and Arabic: {% bi "Subject" %} → Subject المادة. Other sections print the English as before.
"""
from django import template
from django.utils.html import format_html

register = template.Library()

AR = {
    'Academic Performance — Subject Results': 'الأداء الأكاديمي — نتائج المواد',
    'Admission No.': 'رقم القيد', 'Age': 'العمر', 'Behaviour': 'السلوك', 'Class': 'الفصل',
    'Class Age Avg': 'متوسط عمر الفصل', 'Class Average': 'متوسط الفصل', 'Closing Date': 'تاريخ الإغلاق',
    'Days School Opened': 'أيام الدراسة', 'Full Name': 'الاسم الكامل', 'Grade': 'التقدير',
    "Learner's Average": 'معدل الطالب', 'Mark Obtainable': 'الدرجة الكاملة', 'Mark Obtained': 'الدرجة المحصلة',
    'No. in Class': 'عدد الطلاب', 'Position': 'الترتيب', 'Remark': 'الملاحظة', 'Session': 'العام الدراسي',
    'Sex': 'الجنس', 'Skills': 'المهارات', 'Skills & Behaviour Assessment': 'تقييم المهارات والسلوك',
    'Subject': 'المادة', 'Subjects Offered': 'المواد', 'Term': 'الفصل الدراسي', 'Times Present': 'أيام الحضور',
    'Total (100%)': 'المجموع', 'Next Term Begins': 'بداية الفصل القادم',
    "Class Teacher's Remark": 'ملاحظة مربي الفصل', "Class Teacher's Comment": 'ملاحظة مربي الفصل',
    'Signature': 'التوقيع', 'Report Sheet': 'كشف الدرجات', 'End of Term Report': 'تقرير نهاية الفصل',
}


def _bilingual(context):
    lh = context.get('letterhead') or {}
    return bool(lh.get('bilingual'))


@register.simple_tag(takes_context=True)
def bi(context, text):
    """The heading, with its Arabic after it on a bilingual section's report."""
    ar = AR.get(text)
    if ar and _bilingual(context):
        return format_html('{} <span class="ar" dir="rtl" lang="ar">{}</span>', text, ar)
    return text


@register.simple_tag(takes_context=True)
def bi_text(context, english, arabic):
    """Any English with its own Arabic (a skill's name, the head's title…) on a bilingual section's report."""
    if arabic and _bilingual(context):
        return format_html('{} <span class="ar" dir="rtl" lang="ar">{}</span>', english, arabic)
    return english


@register.simple_tag(takes_context=True)
def bi_grade(context, grade):
    """The Arabic remark for a grade (from the section's scale) on a bilingual section's report, else ''."""
    if not grade or not _bilingual(context):
        return ''
    ar = ((context.get('letterhead') or {}).get('grade_ar') or {}).get(grade)
    return format_html(' <span class="ar" dir="rtl" lang="ar">{}</span>', ar) if ar else ''
