"""python manage.py send_test_push <username> — check that push notifications reach someone's phone."""
from django.core.management.base import BaseCommand, CommandError

from mobileapp import push
from mobileapp.models import AppDevice
from users.models import User


class Command(BaseCommand):
    help = "Send a test push notification to every phone a person is signed in on."

    def add_arguments(self, parser):
        parser.add_argument('username')
        parser.add_argument('--message', default='Push notifications are working.')

    def handle(self, username, message, **opts):
        if not push.enabled():
            raise CommandError('Set FCM_SERVICE_ACCOUNT_FILE in .env first (see mobile/PUBLISHING.md).')
        users = list(User.objects.filter(username=username))
        if not users:
            raise CommandError(f'No user called {username}.')
        for user in users:
            devices = AppDevice.objects.filter(user=user, active=True).count()
            if not devices:
                self.stdout.write(f'{username} has not signed in on the app with notifications allowed.')
                continue
            ok = push.send_to_user(user, 'Test notification', message, '/dashboard/')
            self.stdout.write(self.style.SUCCESS(f'Sent to {ok} of {devices} device(s).'))
