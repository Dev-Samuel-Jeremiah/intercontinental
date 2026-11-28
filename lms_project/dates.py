"""
Filtering timestamps by day without slowing the database down.

`scanned_at__date=day` makes the database convert every row's timestamp to a local date before comparing, so no
index can be used and big tables (clock-ins, payments, activity) are read in full. These give the same rows as a
plain time range, which the database can answer from an index:

    StaffClockLog.objects.filter(**on_days('scanned_at', day))             # that day
    Payment.objects.filter(**on_days('created_at', first, last))           # first … last, both included
    Payment.objects.filter(**since('created_at', first))                    # from that day on
"""
from datetime import date, datetime, time, timedelta

from django.utils import timezone


def start_of(day):
    """The first moment of a day (a date, a datetime or 'YYYY-MM-DD'), in the school's time zone."""
    if isinstance(day, str):
        day = date.fromisoformat(day)
    elif isinstance(day, datetime):
        day = timezone.localtime(day).date() if timezone.is_aware(day) else day.date()
    return timezone.make_aware(datetime.combine(day, time.min))


def on_days(field, first, last=None):
    """Timestamps on `first` (… through `last`)."""
    return {f'{field}__gte': start_of(first), f'{field}__lt': start_of(last if last is not None else first)
            + timedelta(days=1)}


def since(field, first):
    """Timestamps on or after the day `first`."""
    return {f'{field}__gte': start_of(first)}


def until(field, last):
    """Timestamps on or before the day `last`."""
    return {f'{field}__lt': start_of(last) + timedelta(days=1)}


def before(field, day):
    """Timestamps before the day `day`."""
    return {f'{field}__lt': start_of(day)}


def after(field, day):
    """Timestamps after the day `day`."""
    return {f'{field}__gte': start_of(day) + timedelta(days=1)}
