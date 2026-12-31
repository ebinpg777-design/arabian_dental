# Public Holiday Wishes (`ebshel_public_holiday_wish`)

Odoo 20 module, depends on `hr_holidays` and `ebshel_backend_theme`.

1. Open Time Off > Configuration > Public Holidays.
2. Press **Suggest Wishes**: every coming holiday we know gets a ready-made wish
   (with holidays ticked, only those). Your own wishes are never replaced. Or write
   one in the **Wishes** column. The words up to the first `!` are the headline.
   It can be translated.
   **Quiet Day** shows the wish on a calm card, for a day of mourning or prayer.
3. On the day, everyone the holiday is for sees it above the apps of the home
   screen: a festive card with their own photo from the employee profile. A holiday
   with no wish shows nothing.

"Everyone the holiday is for": the users of its company, and with a working
schedule on it only the employees of that schedule. The day is the company's own
day (its time zone).

Another screen shows the same card with `<HolidayWishes/>`
(`@ebshel_public_holiday_wish/holiday_wishes`).
