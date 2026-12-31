# Part of ebshel_festival_wish. See LICENSE file for full copyright and licensing details.
from freezegun import freeze_time

from odoo.exceptions import AccessError, ValidationError
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestFestivalWish(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.company.tz = 'Asia/Kolkata'
        cls.user = new_test_user(cls.env, login='wish_reader', groups='base.group_user')
        cls.Wish = cls.env['ebshel.festival.wish']
        cls.Wish.search([]).active = False
        cls.day = cls.Wish.create({'name': 'Spring Day', 'wish': 'Happy Spring Day! Enjoy the sun.', 'date': '2031-05-10'})

    def cards(self, moment='2031-05-10 06:00:00'):
        with freeze_time(moment):
            return self.Wish.with_user(self.user).get_todays_wishes()

    def test_shown_on_the_day_only(self):
        """The company's day, not the server's: 18:30 UTC is midnight in India."""
        self.assertFalse(self.cards('2031-05-09 18:29:00'))
        self.assertTrue(self.cards('2031-05-09 18:31:00'))
        self.assertTrue(self.cards('2031-05-10 18:29:00'))
        self.assertFalse(self.cards('2031-05-10 18:31:00'))
        self.assertFalse(self.cards('2032-05-10 06:00:00'), "its date moves: not again by itself")

    def test_every_year(self):
        self.day.yearly = True
        self.assertTrue(self.cards('2032-05-10 06:00:00'))
        self.assertFalse(self.cards('2030-05-10 06:00:00'), "not before it began")

    def test_several_days_over_the_turn_of_the_year(self):
        self.day.write({'date': '2031-12-31', 'date_end': '2032-01-01', 'yearly': True})
        for moment, shown in (('2032-12-30', False), ('2032-12-31', True), ('2033-01-01', True), ('2033-01-02', False)):
            self.assertEqual(bool(self.cards(moment + ' 06:00:00')), shown, moment)
        with self.assertRaises(ValidationError):
            self.day.date_end = '2031-12-01'

    def test_headline_and_message(self):
        for wish, quiet, headline, message in (
                ('Happy Spring Day {year}! Enjoy. And rest!', False, 'Happy Spring Day 2031!', 'Enjoy. And rest!'),
                ('Happy Spring Day!', False, 'Happy Spring Day!', ''),
                ('Enjoy the sun', False, 'Spring Day', 'Enjoy the sun'),
                ('A day of peace. We remember.', True, 'A day of peace', 'We remember.')):
            self.day.write({'wish': wish, 'quiet': quiet})
            card = self.cards()[0]
            self.assertEqual((card['headline'], card['message'], card['quiet']), (headline, message, quiet))

    def test_the_reader_by_name_and_photo(self):
        for name, called in (('ANAND KUMAR', 'Anand'), ('K. Priya', 'Priya'), ('Al', 'Al')):
            self.user.name = name
            self.assertEqual(self.cards()[0]['to'], called)
        self.assertFalse(self.cards()[0]['photo'])
        employee = self.env['hr.employee'].create({'name': 'Wish Reader', 'user_id': self.user.id})
        self.assertIn(f'/hr.employee.public/{employee.id}/avatar_128', self.cards()[0]['photo'])

    def test_hidden_or_another_companys(self):
        self.day.company_id = self.env['res.company'].create({'name': 'Elsewhere'})
        self.assertFalse(self.cards())
        self.day.write({'company_id': False, 'active': False})
        self.assertFalse(self.cards())

    def test_only_an_officer_writes_the_list(self):
        with self.assertRaises(AccessError):
            self.day.with_user(self.user).write({'wish': 'Mine'})
        officer = new_test_user(self.env, login='wish_officer', groups='hr.group_hr_user')
        self.day.with_user(officer).write({'wish': 'Ours'})

    def test_the_list_that_comes_with_it(self):
        days = self.Wish.with_context(active_test=False).search([]) - self.day
        self.assertGreater(len(days), 15)
        for day in days:
            headline, message = day._split(2031)
            self.assertNotEqual(headline, day.name)
            self.assertTrue(message)
            self.assertNotIn('{', headline + message)
