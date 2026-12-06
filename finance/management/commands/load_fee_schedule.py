"""
Load a term's fee schedule from a JSON list (one entry per fee) with the fee-analysis PDFs beside it:

    manage.py load_fee_schedule --schema SCHOOL --term 2 --spec fees.json --files ./pdfs [--apply]

Each entry: {"name", "amount", "level" or "class", "applies_to" (ALL/NEW/RETURNING), "islamiyya" ("", WITH,
WITHOUT), "inclusions": [...], "description", "pdf": "file name"}. A fee with the same name and term is updated, not
added twice. Without --apply it only shows what it would do.
"""
import json
import os
from decimal import Decimal

from django.core.files import File
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction


class Command(BaseCommand):
    help = "Load a term's fee schedule (with fee-analysis PDFs) from a JSON list."

    def add_arguments(self, parser):
        parser.add_argument('--tenant', help='School subdomain (default: the only school).')
        parser.add_argument('--term', type=int, required=True)
        parser.add_argument('--spec', required=True)
        parser.add_argument('--files', required=True)
        parser.add_argument('--apply', action='store_true')

    def handle(self, *args, **opts):
        from academics.models import Term
        from finance.models import FeeStructure
        from tenants.middleware import set_current_tenant
        from tenants.models import Tenant
        from users.models import Class
        tenant = (Tenant.objects.get(subdomain=opts['tenant']) if opts.get('tenant') else Tenant.objects.get())
        set_current_tenant(tenant)
        term = Term.objects.select_related('session').filter(pk=opts['term']).first()
        if term is None:
            raise CommandError('No such term.')
        with open(opts['spec']) as f:
            spec = json.load(f)
        levels = {' '.join(lv.upper().split()) for lv in Class.objects.values_list('level', flat=True) if lv}
        problems = []
        for e in spec:
            if e.get('level') and ' '.join(e['level'].upper().split()) not in levels:
                problems.append(f"{e['name']}: no class has the level {e['level']!r}")
            if e.get('pdf') and not os.path.exists(os.path.join(opts['files'], e['pdf'])):
                problems.append(f"{e['name']}: missing {e['pdf']}")
        if problems:
            raise CommandError('Nothing loaded:\n' + '\n'.join(problems))
        added = updated = 0
        with transaction.atomic():
            for e in spec:
                fee = FeeStructure.objects.filter(tenant=tenant, term=term, name=e['name'], is_active=True).first()
                new = fee is None
                fee = fee or FeeStructure(tenant=tenant, term=term, name=e['name'])
                fee.session = term.session
                fee.amount = Decimal(str(e['amount']))
                fee.category = e.get('category', 'FEE')
                fee.level = ' '.join((e.get('level') or '').upper().split())
                fee.school_class = Class.objects.get(name=e['class']) if e.get('class') else None
                fee.applies_to = e.get('applies_to', 'ALL')
                fee.islamiyya = e.get('islamiyya', '')
                fee.inclusions = '\n'.join(e.get('inclusions') or [])
                fee.description = e.get('description', '')
                fee.is_compulsory = e.get('compulsory', True)
                if e.get('pdf') and opts['apply']:          # a trial run never writes files
                    with open(os.path.join(opts['files'], e['pdf']), 'rb') as f:
                        fee.attachment.save(e['pdf'], File(f), save=False)
                fee.save()
                added += new
                updated += not new
                self.stdout.write(f"{'+' if new else '~'} {fee.name}: ₦{fee.amount:,.0f}")
            if not opts['apply']:
                transaction.set_rollback(True)
        self.stdout.write(self.style.SUCCESS(
            f"{'Loaded' if opts['apply'] else 'Would load'}: {added} new, {updated} updated, for {term}."))
