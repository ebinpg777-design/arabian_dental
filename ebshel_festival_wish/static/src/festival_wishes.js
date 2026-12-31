import { Component, onMounted, onWillUnmount, proxy, t, useProps } from "@odoo/owl";
import { browser } from "@web/core/browser/browser";
import { useService } from "@web/core/utils/hooks";
import { HomeMenu } from "@ebshel_backend_theme/webclient/home_menu/home_menu";

const SEEN = "ebshel_festival_wish.seen";
const STAYS_OPEN = 9000;

/**
 * Today's festival wishes, one festive card each; nothing on any other day.
 * They float in the corner and take no room on the page: open by themselves once a day
 * on a device, then a tab on the edge of the screen that opens them again. The cross puts them away until
 * the next festival.
 * Asked for after the screen is up: a slow or failed answer shows nothing.
 */
export class FestivalWishes extends Component {
    static template = "ebshel_festival_wish.FestivalWishes";

    // false on a screen that shows the person's photo already
    props = useProps({ photo: t.boolean().optional(true) });

    setup() {
        this.orm = useService("orm");
        this.state = proxy({ wishes: [], open: false });
        // the headline is written in another hand each time the card is shown
        this.hand = 1 + Math.floor(Math.random() * 4);
        this.pieces = [...Array(22).keys()];
        onMounted(async () => {
            try {
                this.state.wishes = await this.orm.silent.call(
                    "ebshel.festival.wish", "get_todays_wishes", []);
            } catch {
                this.state.wishes = [];
            }
            if (!this.state.wishes.length) {
                return;
            }
            const seen = browser.localStorage.getItem(SEEN);
            if (seen === `${this.today} away`) {
                this.state.wishes = [];
            } else if (seen !== this.today) {
                this.state.open = true;
                this.timer = browser.setTimeout(() => this.toggle(), STAYS_OPEN);
            }
        });
        onWillUnmount(() => browser.clearTimeout(this.timer));
    }

    /** The day and its festivals: a second one on the same day opens again. */
    get today() {
        return [new Date().toDateString(), ...this.state.wishes.map((w) => w.id)].join(" ");
    }

    /** Opened by hand it stays until it is folded by hand. Seen once it was folded:
     *  who left the screen before that gets it open on the next one. */
    toggle() {
        browser.clearTimeout(this.timer);
        this.state.open = !this.state.open;
        browser.localStorage.setItem(SEEN, this.today);
    }

    putAway() {
        browser.clearTimeout(this.timer);
        browser.localStorage.setItem(SEEN, `${this.today} away`);
        this.state.wishes = [];
    }
}

HomeMenu.components = { ...HomeMenu.components, FestivalWishes };
