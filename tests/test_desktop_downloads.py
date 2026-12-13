"""
The desktop app downloads: the home page offers only the installers that are published (desktop.json),
/download/<kind>/ sends people to the current file, and /app/config/ tells installed apps the newest version.
"""
import json
import shutil
import tempfile

from django.test import override_settings

from mobileapp import desktop

from .factories import TenantTestCase, make_school

MANIFEST = {
    'version': '1.0.2',
    'files': {
        'windows': {'file': 'desktop/1.0.2/Intercontinental-School-Setup-1.0.2.exe', 'size': 126_000_000, 'version': '1.0.2'},
        'windows_legacy': {'file': 'desktop/1.0.2/Intercontinental-School-Setup-1.0.2-Windows7.exe', 'size': 150_000_000,
                           'version': '1.0.2'},
        'linux_appimage': {'file': 'desktop/1.0.1/Intercontinental-School-1.0.1-Linux-x86_64.AppImage', 'size': 100_000_000,
                           'version': '1.0.1'},
        'nonsense': {'file': 'x'},
    },
}


class DesktopDownloadTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.settings_ = override_settings(DESKTOP_DOWNLOADS_DIR=self.dir)
        self.settings_.enable()
        self.addCleanup(self.settings_.disable)
        desktop._cache.update(mtime=None, data={})

    def publish(self, data):
        with open(f'{self.dir}/desktop.json', 'w') as fh:
            json.dump(data, fh)
        desktop._cache.update(mtime=None, data={})

    def get(self, path):
        return self.client.get(path, HTTP_HOST=self.host(self.school))

    def test_nothing_published_means_no_section(self):
        page = self.get('/')
        self.assertNotContains(page, 'id="app"')
        self.assertNotContains(page, '<a href="#app">')
        self.assertEqual(self.get('/download/windows/').status_code, 404)
        self.assertEqual(self.get('/app/config/').json()['desktop_latest_version'], '')

    def test_published_installers_are_offered(self):
        self.publish(MANIFEST)
        page = self.get('/')
        self.assertContains(page, 'id="app"')
        self.assertContains(page, 'href="/download/windows/"')
        self.assertContains(page, 'href="/download/windows_legacy/"')
        self.assertContains(page, 'href="/download/linux_appimage/"')
        self.assertNotContains(page, '/download/macos/')                     # not built yet: not offered
        self.assertContains(page, 'Windows 7, 8 and 8.1')
        self.assertEqual([d['key'] for d in desktop.downloads()], ['windows', 'windows_legacy', 'linux_appimage'])

    def test_download_link_points_at_the_current_file(self):
        self.publish(MANIFEST)
        r = self.get('/download/windows_legacy/')
        self.assertEqual(r.status_code, 302)
        self.assertEqual(r['Location'], '/downloads/desktop/1.0.2/Intercontinental-School-Setup-1.0.2-Windows7.exe')
        self.assertEqual(self.get('/download/nonsense/').status_code, 404)
        self.assertEqual(self.get('/download/').status_code, 302)

    def test_installed_apps_learn_the_newest_version(self):
        self.publish(MANIFEST)
        cfg = self.get('/app/config/').json()
        self.assertEqual(cfg['desktop_latest_version'], '1.0.2')
        self.assertEqual(cfg['desktop_min_version'], '1.0.0')
        self.assertTrue(cfg['downloads_page'].endswith('/download/'))

    def test_a_broken_manifest_offers_nothing(self):
        with open(f'{self.dir}/desktop.json', 'w') as fh:
            fh.write('{not json')
        desktop._cache.update(mtime=None, data={})
        self.assertEqual(desktop.downloads(), [])
        self.assertNotContains(self.get('/'), 'id="app"')
