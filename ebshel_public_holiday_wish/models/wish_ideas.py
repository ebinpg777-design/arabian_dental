# Part of ebshel_public_holiday_wish. See LICENSE file for full copyright and licensing details.
"""Ready-made wishes, by a word in the holiday's name: (pattern, wish, quiet).

Up to the first "!" (or the first full stop on a quiet day) is the headline of the
card, the rest its message. First match wins. A day of mourning is quiet: no
"Happy", no confetti.
"""
import re

WISH_IDEAS = [(re.compile(pattern, re.I), wish, quiet) for pattern, wish, quiet in [
    (r"new year'?s eve", "Goodbye {year}, hello {next}! Thank you for every smile you helped create this year.", False),
    (r'new year', "Happy New Year {year}! New year, new smiles, new milestones. Let's make it our brightest one yet.", False),
    (r'christmas|x-?mas', "Merry Christmas! May your home be full of love, laughter and plenty of cake.", False),
    (r'good friday', "A blessed Good Friday. Wishing you and your family peace, hope and quiet strength.", True),
    (r'easter', "Happy Easter! New hope, new joy and a fresh start for you and your family.", False),
    (r'diwali|deepavali', "Happy Diwali! May your home glow with light and your days sparkle with joy.", False),
    (r'dussehra|dasara|vijaya ?dashami', "Happy Dussehra! May every good effort of yours end in victory.", False),
    (r'onam|thiruvonam', "Happy Onam! May your days bloom like a pookalam and your table never be short of payasam.", False),
    (r'vishu', "Happy Vishu! May the first sight of the year bring you a whole year of golden days.", False),
    (r'pongal|sankranti', "Happy Pongal! May joy and plenty overflow in your home.", False),
    (r'holi\b', "Happy Holi! Splash in the colours, share the sweets and laugh out loud today.", False),
    (r'janmashtami', "Happy Janmashtami! May Lord Krishna fill your home with music, love and joy.", False),
    (r'ram(a)? navami', "Happy Rama Navami! May truth, courage and peace walk with you always.", False),
    (r'shivaratri|sivarathri', "Blessed Maha Shivaratri! May Lord Shiva bless you with strength and peace.", False),
    (r'ganesh|vinayaka', "Happy Ganesh Chaturthi! May every hurdle move aside and every beginning be a lucky one.", False),
    (r'muharram|ashura', "Peace be with you this Muharram. Wishing you and your family a day of calm and reflection.", True),
    (r'bakrid|eid.{0,5}(adha|zuha)', "Eid Mubarak! May your sacrifices be rewarded and your home be full of blessings.", False),
    (r'ramzan|ramadan|eid|fitr', "Eid Mubarak! May your day be sweet, your table full and your heart at peace.", False),
    (r'milad|mawlid|prophet', "Blessed Milad-un-Nabi! May peace, kindness and mercy guide your days.", False),
    (r'independence', "Happy Independence Day! Proud of our nation, proud of the people who build it every day. Jai Hind.", False),
    (r'republic', "Happy Republic Day! One nation, one team, countless smiles. Jai Hind.", False),
    (r'gandhi', "Happy Gandhi Jayanti! Small acts of truth and kindness still change the world.", False),
    (r'may day|labou?r|workers', "Happy Workers' Day! Your skilled hands make it all possible. Today, let them rest.", False),
    (r'kerala piravi|kerala day', "Happy Kerala Piravi! Proud of our land, our language and our people.", False),
]]


def wish_idea(name, year):
    """The ready-made (wish, quiet) for a holiday, or None when we have none."""
    for pattern, wish, quiet in WISH_IDEAS:
        if pattern.search(name or ''):
            return wish.format(year=year, next=year + 1), quiet
    return None


def split_wish(wish, quiet, name):
    """(headline, message) of a wish. One without a headline of its own gets the
    holiday's name."""
    match = re.match(r'(.{3,45}?!)(?:\s+(.*))?$' if not quiet else r'(.{3,45}?[.!])(?:\s+(.*))?$', wish, re.S)
    if match:
        headline = match[1].rstrip('.') if quiet else match[1]
        return headline, (match[2] or '').strip()
    return (name, wish) if name else (wish, '')
