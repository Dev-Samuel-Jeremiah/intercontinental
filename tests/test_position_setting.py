"""School Settings › Result Sheet Layout: the school switches the class position (and subject positions) on or off
for every report card."""
from results.models import ResultSheetSettings
from tenants.middleware import set_current_tenant

from .factories import TenantTestCase, make_admin, make_school


class PositionSettingTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        self.client.force_login(self.admin)

    def save(self, **ticked):
        data = {'action': 'save_result_layout', 'theme': 'classic_gold', **{k: 'on' for k, v in ticked.items() if v}}
        return self.client.post('/settings/', data, HTTP_HOST=self.host(self.school))

    def test_switch_class_position_on_and_off(self):
        page = self.client.get('/settings/', HTTP_HOST=self.host(self.school))
        self.assertContains(page, 'Show Class Position')
        self.save(show_position=True, show_subject_position=True)
        set_current_tenant(self.school)
        rs = ResultSheetSettings.objects.get(tenant=self.school)
        self.assertTrue(rs.show_position and rs.show_subject_position)
        self.save(show_position=False)
        rs.refresh_from_db()
        self.assertFalse(rs.show_position)
        self.assertFalse(rs.show_subject_position)
