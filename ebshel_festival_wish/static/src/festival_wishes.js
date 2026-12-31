import { Component, onMounted, proxy, t, useProps } from "@odoo/owl";
import { browser } from "@web/core/browser/browser";
import { useService } from "@web/core/utils/hooks";
import { HomeMenu } from "@ebshel_backend_theme/webclient/home_menu/home_menu";

const CLOSED = "ebshel_festival_wish.closed";

/**
 * Today's festival wishes, one festive card each; nothing on any other day.
 * The cross closes a card for the day on this device, and the page is its own length again.
 * Asked for after the screen is up: a slow or failed answer shows nothing.
 */
export class FestivalWishes extends Component {
    static template = "ebshel_festival_wish.FestivalWishes";

    // false on a screen that shows the person's photo already: a star instead
    props = useProps({ photo: t.boolean().optional(true) });

    setup() {
        this.orm = useService("orm");
        this.state = proxy({ wishes: [] });
        // the headline is written in another hand each time the card is shown
        this.hand = 1 + Math.floor(Math.random() * 4);
        this.pieces = [...Array(22).keys()];
        onMounted(async () => {
            try {
                const wishes = await this.orm.silent.call(
                    "ebshel.festival.wish", "get_todays_wishes", []);
                const closed = this.closed;
                this.state.wishes = wishes.filter((w) => !closed.includes(w.id));
            } catch {
                this.state.wishes = [];
            }
        });
    }

    /** The cards closed today on this device. */
    get closed() {
        try {
            const kept = JSON.parse(browser.localStorage.getItem(CLOSED));
            return kept.day === new Date().toDateString() ? kept.ids : [];
        } catch {
            return [];
        }
    }

    close(wish) {
        const ids = [...this.closed, wish.id];
        browser.localStorage.setItem(CLOSED, JSON.stringify({ day: new Date().toDateString(), ids }));
        this.state.wishes = this.state.wishes.filter((w) => w.id !== wish.id);
    }
}

HomeMenu.components = { ...HomeMenu.components, FestivalWishes };
