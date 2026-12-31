# Part of ebshel_public_holiday_wish. See LICENSE file for full copyright and licensing details.
{
    "name": "Public Holiday Wishes",
    "version": "20.0.1.0.0",
    "category": "Human Resources/Time Off",
    "summary": "Write a wish on a public holiday and everyone sees it on the home screen that day.",
    "description": """
Public Holiday Wishes
=====================
* **Wishes** is a column of Time Off > Configuration > Public Holidays.
* On the day itself everyone the holiday is for sees the wish above the apps of
  the home screen: a festive card with their own photo from the employee profile.
* A public holiday with no wish shows nothing.
    """,
    "author": "Ebshel Technologies LLP",
    "maintainer": "Ebshel Technologies LLP",
    "website": "https://ebshel.com",
    "support": "ebinpg777@gmail.com",
    "license": "OPL-1",
    "depends": ["hr_holidays", "ebshel_backend_theme"],
    "data": ["views/resource_calendar_leaves_views.xml"],
    "assets": {
        "web.assets_backend": ["ebshel_public_holiday_wish/static/src/**/*"],
    },
    "images": ["static/description/icon.png"],
    "installable": True,
    "application": False,
}
