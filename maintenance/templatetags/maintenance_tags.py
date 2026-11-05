from django import template

register = template.Library()


@register.simple_tag
def maintenance_state():
    from maintenance import services
    return services.current()
