# Part of ebshel_festival_wish. See LICENSE file for full copyright and licensing details.
{
    "name": "Festival Wishes",
    "version": "20.0.1.1.0",
    "category": "Human Resources/Employees",
    "summary": "A festive card on everyone's home screen on the days the company celebrates.",
    "description": """
Festival Wishes
===============
* A list of the days the company celebrates, each with its wish: Employees >
  Festival Wishes. It comes filled with the usual ones.
* On the day itself everyone sees the wish in the corner of the home screen: a
  festive card with their name and their own photo from the employee profile. It
  opens once, then folds into a small tab on the edge of the screen; a tap opens it again. It floats:
  the page under it keeps its place and gets no longer.
* It has nothing to do with Time Off: a day on this list is a working day like any
  other.
* **Every Year** for a day that keeps its date. The others (Diwali, Eid, Onam) get
  their new date once a year.
* **Quiet Day** for a day of mourning or prayer: a calm card, no confetti.
    """,
    "author": "Ebshel Technologies LLP",
    "maintainer": "Ebshel Technologies LLP",
    "website": "https://ebshel.com",
    "support": "ebinpg777@gmail.com",
    "license": "OPL-1",
    "depends": ["hr", "ebshel_backend_theme"],
    "data": [
        "security/ir.access.csv",
        "data/festivals.xml",
        "views/festival_wish_views.xml",
    ],
    "assets": {
        "web.assets_backend": ["ebshel_festival_wish/static/src/**/*"],
    },
    "images": ["static/description/icon.png"],
    "installable": True,
    "application": False,
}
