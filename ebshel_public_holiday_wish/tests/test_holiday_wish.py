# Part of ebshel_public_holiday_wish. See LICENSE file for full copyright and licensing details.
from datetime import datetime

from freezegun import freeze_time

from odoo.tests import TransactionCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestHolidayWish(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.company.tz = 'Asia/Kolkata'
        cls.user = new_test_user(cls.env, login='wish_reader', groups='base.group_user')
        cls.Leaves = cls.env['resource.calendar.leaves']
        # 10 May 2031 in India, as Odoo stores it
        cls.holiday = cls.Leaves.create({
            'name': 'Spring Day', 'wish': 'Happy Spring Day to all', 'company_id': cls.env.company.id,
            'date_from': datetime(2031, 5, 9, 18, 30), 'date_to': datetime(2031, 5, 10, 18, 29, 59),
        })

    def wishes(self, moment):
        with freeze_time(moment):
            return [w['wish'] for w in self.Leaves.with_user(self.user).get_todays_wishes()]

    def test_shown_on_the_day_only(self):
        """The company's day, not the server's: 18:30 UTC is midnight in India."""
        self.assertEqual(self.wishes('2031-05-09 18:29:00'), [])
        self.assertEqual(self.wishes('2031-05-09 18:31:00'), ['Happy Spring Day to all'])
        self.assertEqual(self.wishes('2031-05-10 18:29:00'), ['Happy Spring Day to all'])
        self.assertEqual(self.wishes('2031-05-10 18:31:00'), [])

    def test_no_wish_shows_nothing(self):
        for empty in (False, '   '):
            self.holiday.wish = empty
            self.assertEqual(self.wishes('2031-05-10 06:00:00'), [])

    def test_not_a_colleagues_time_off(self):
        """Only a public holiday speaks: somebody's own absence never does."""
        self.holiday.resource_id = self.env['resource.resource'].create({'name': 'Someone'})
        self.assertEqual(self.wishes('2031-05-10 06:00:00'), [])

    def test_not_another_company(self):
        self.holiday.company_id = self.env['res.company'].create({'name': 'Elsewhere'})
        self.assertEqual(self.wishes('2031-05-10 06:00:00'), [])

    def test_a_schedules_holiday_is_for_its_people(self):
        calendar = self.env['resource.calendar'].create({'name': 'Night shift'})
        self.holiday.calendar_id = calendar
        self.assertEqual(self.wishes('2031-05-10 06:00:00'), [])
        self.env['hr.employee'].create({
            'name': 'Wish Reader', 'user_id': self.user.id, 'resource_calendar_id': calendar.id})
        self.assertEqual(self.wishes('2031-05-10 06:00:00'), ['Happy Spring Day to all'])

    def test_the_readers_own_photo(self):
        with freeze_time('2031-05-10 06:00:00'):
            self.assertFalse(self.Leaves.with_user(self.user).get_todays_wishes()[0]['photo'])
            employee = self.env['hr.employee'].create({'name': 'Wish Reader', 'user_id': self.user.id})
            self.assertIn(f'/hr.employee.public/{employee.id}/avatar_128',
                          self.Leaves.with_user(self.user).get_todays_wishes()[0]['photo'])

    def card(self):
        with freeze_time('2031-05-10 06:00:00'):
            return self.Leaves.with_user(self.user).get_todays_wishes()[0]

    def test_headline_and_message(self):
        for wish, headline, message in (
                ('Happy Spring Day! Enjoy the sun. And rest!', 'Happy Spring Day!', 'Enjoy the sun. And rest!'),
                ('Happy Spring Day!', 'Happy Spring Day!', ''),
                ('Enjoy the sun', 'Spring Day', 'Enjoy the sun')):
            self.holiday.wish = wish
            card = self.card()
            self.assertEqual((card['headline'], card['message']), (headline, message))

    def test_the_reader_is_named(self):
        for name, called in (('ANAND KUMAR', 'Anand'), ('K. Priya', 'Priya'), ('Al', 'Al')):
            self.user.name = name
            self.assertEqual(self.card()['to'], called)

    def test_suggested_wishes(self):
        def holiday(name, day, **values):
            return self.Leaves.create({'name': name, 'company_id': self.env.company.id,
                                       'date_from': datetime(2031, day[0], day[1], 18, 30),
                                       'date_to': datetime(2031, day[0], day[1] + 1, 18, 29, 59), **values})
        new_year = self.Leaves.create({'name': "New Year's Day", 'company_id': self.env.company.id,
                                       'date_from': datetime(2030, 12, 31, 18, 30), 'date_to': datetime(2031, 1, 1, 18, 29, 59)})
        friday = holiday('Good Friday', (4, 10))
        own = holiday('Christmas Day', (12, 24), wish='Our own words')
        unknown = holiday('Stocktaking', (6, 1))
        (new_year | friday | own | unknown).action_suggest_wishes()
        self.assertTrue(new_year.wish.startswith('Happy New Year 2031!'), "the year in India, not in UTC")
        self.assertTrue(friday.wish_quiet)
        self.assertNotIn('Happy', friday.wish)
        self.assertEqual(own.wish, 'Our own words')
        self.assertFalse(unknown.wish)
