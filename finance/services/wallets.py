"""
Family wallets for many students at once. Brothers and sisters share one wallet: the one belonging to the oldest
child on the school's records with the same parent email (see finance.views._get_family_wallet_for_student).
"""
from finance.models import Wallet
from users.models import Student


def family_wallets(students, create=True):
    """{student id: the family's wallet} in a few queries. A family with no wallet yet gets one (create=True) or
    is left out (create=False: just looking, e.g. the fee desk's class tiles)."""
    students = list(students)
    emails = {s.parent_email for s in students if s.parent_email}
    oldest = {}
    if emails:
        for sid, email in Student.objects.filter(parent_email__in=emails).order_by('id').values_list('id', 'parent_email'):
            oldest.setdefault(email, sid)
    owner = {s.pk: oldest.get(s.parent_email, s.pk) if s.parent_email else s.pk for s in students}
    wallets = {w.student_id: w for w in Wallet.objects.filter(student_id__in=set(owner.values()))}
    if create:
        for sid in set(owner.values()) - set(wallets):
            wallets[sid], _ = Wallet.objects.get_or_create(student_id=sid)
    return {s.pk: wallets[owner[s.pk]] for s in students if owner[s.pk] in wallets}
