# Part of ebshel_time_off_calendar. See LICENSE file for full copyright and licensing details.
from . import models


def uninstall_hook(env):
    """Overview goes back behind My Time, where Odoo puts it."""
    menu = env.ref('hr_holidays.menu_hr_holidays_dashboard', raise_if_not_found=False)
    if menu:
        menu.sequence = 2
