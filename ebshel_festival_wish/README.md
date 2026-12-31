# Festival Wishes (`ebshel_festival_wish`)

Odoo 20 module, depends on `hr` and `ebshel_backend_theme`.

**Employees > Festival Wishes** lists the days the company celebrates, each with its
wish. It comes filled with the usual ones; change, add or switch off any of them. On
the day everyone sees a festive card on the home screen with their name and their
photo from the employee profile.

It has nothing to do with Time Off: a day on this list is a working day like any other.

* The words up to the first `!` are the headline, the rest the message. `{year}`
  becomes the year. A wish can be translated.
* **Every Year**: the same date every year. A festival whose date moves is given its
  new date once a year (filter *Needs a new date*).
* **Quiet Day**: a calm card with no confetti, for a day of mourning or prayer.

Another screen shows the same card with `<FestivalWishes/>`
(`@ebshel_festival_wish/festival_wishes`).

The fonts in `static/fonts` are under the SIL Open Font License.
