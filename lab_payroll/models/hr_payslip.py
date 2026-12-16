import re

from odoo import models


class HrPayslip(models.Model):
    _inherit = 'hr.payslip'

    def _lab_words(self):
        """The net pay in words as the lab's invoice writes amounts: every word
        capitalised but "and" - "Forty-One Thousand and Thirty-Four Rupees"."""
        self.ensure_one()
        return re.sub(r'\b[A-Za-z]+\b',
                      lambda m: 'and' if m.group().lower() == 'and' else m.group()[:1].upper() + m.group()[1:],
                      self.net_in_words or '')

    def _lab_days(self):
        """[(label, days)] of the days strip, the ones that are nothing left out
        but the month and the paid days."""
        self.ensure_one()
        days = [
            (self.env._("Days in month"), self.days_month - self.days_out, True),
            (self.env._("Paid days"), self.days_paid, True),
            (self.env._("Weekly offs"), self.days_weekly_off, False),
            (self.env._("Holidays"), self.days_holiday, False),
            (self.env._("Leave taken"), self.days_leave, True),
            (self.env._("Loss of pay"), self.days_lop, True),
        ]
        return [(label, '%g' % round(value, 2)) for label, value, always in days if always or value]
