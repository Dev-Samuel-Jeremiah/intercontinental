from django import template

from results.models import AssessmentScheme

register = template.Library()


@register.simple_tag(takes_context=True)
def ca_scheme(context, school_class=None):
    """{% ca_scheme as ca %} — the school's assessment columns, labels and maximums;
    {% ca_scheme some_class as ca %} — that class's (the exam alone out of 100 for a class that does no CA)."""
    request = context.get('request')
    tenant = getattr(request, 'tenant', None)
    if tenant is None:
        from tenants.middleware import get_current_tenant
        tenant = get_current_tenant()
    cache = getattr(request, '_ca_scheme', None) if request is not None else None
    if cache is None:
        cache = AssessmentScheme.for_tenant(tenant)
        if request is not None:
            request._ca_scheme = cache
    if school_class not in (None, ''):      # the class's section's own marking, or the exam alone for a no-CA class
        return AssessmentScheme.for_class(school_class, tenant)
    return cache


@register.filter
def score(result, field):
    """{{ tr|score:'ca1_score' }}"""
    return getattr(result, field, 0) or 0


@register.filter
def ca_total(result, scheme):
    return sum(getattr(result, c['field'], 0) or 0 for c in scheme.ca_columns)


@register.filter
def part(result, key):
    """{{ tr|part:'ass_1' }} — a typed part mark on a detailed score sheet ('' when never typed)."""
    v = (getattr(result, 'parts', None) or {}).get(key)
    if v is None:
        return ''
    return int(v) if float(v) == int(float(v)) else v
