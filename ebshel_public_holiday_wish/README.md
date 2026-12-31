# Public Holiday Wishes (`ebshel_public_holiday_wish`)

Odoo 20 module, depends on `hr_holidays` and `ebshel_backend_theme`.

1. Open Time Off > Configuration > Public Holidays.
2. Write the wish in the **Wishes** column of a holiday, e.g. *Merry Christmas to
   you and your family*. It can be translated.
3. On the day, everyone the holiday is for sees it above the apps of the home
   screen: a festive card with their own photo from the employee profile. A holiday
   with no wish shows nothing.

"Everyone the holiday is for": the users of its company, and with a working
schedule on it only the employees of that schedule. The day is the company's own
day (its time zone).

Another screen shows the same card with `<HolidayWishes/>`
(`@ebshel_public_holiday_wish/holiday_wishes`).
