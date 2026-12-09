"""
Write the head of school's remark on every report sheet that has none: the school's comment for the learner's
average (results/head_remarks.py). Remarks the head has written are left alone.

    python manage.py fill_head_remarks              # the current term of every school
    python manage.py fill_head_remarks --term 7     # one term (and its session)
    python manage.py fill_head_remarks --refresh    # also bring the portal's earlier remarks up to today's comments
"""
from django.core.management.base import BaseCommand

from academics.models import Term
from tenants.middleware import set_current_tenant
from tenants.models import Tenant

from results.head_remarks import fill, refresh


class Command(BaseCommand):
    help = "Write the missing head of school's remarks for a term."

    def add_arguments(self, parser):
        parser.add_argument('--term', type=int, help='Term id (default: each school\'s current term)')
        parser.add_argument('--refresh', action='store_true',
                            help="Rewrite the portal's own earlier remarks in today's words (typed ones are kept)")

    def handle(self, *args, **opts):
        for tenant in Tenant.objects.all():
            set_current_tenant(tenant)
            terms = Term._default_manager.filter(tenant=tenant).select_related('session')
            term = terms.filter(pk=opts['term']).first() if opts.get('term') else terms.filter(is_active=True).first()
            if term is None or term.session_id is None:
                continue
            if opts.get('refresh'):
                changed, same, typed = refresh(term, term.session)
                self.stdout.write(f'{tenant.name}: {changed} automatic remarks updated, {same} already right, '
                                  f'{typed} typed by the head kept')
            written, kept, empty = fill(term, term.session)
            self.stdout.write(f'{tenant.name}: {term.name} {term.session.name} — {written} remarks written, '
                              f'{kept} already had one, {empty} with no scores yet')
        set_current_tenant(None)
