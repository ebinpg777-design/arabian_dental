import { Component, onMounted, proxy, t, useProps } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";
import { HomeMenu } from "@ebshel_backend_theme/webclient/home_menu/home_menu";

/**
 * Today's festival wishes, one festive card each; nothing on any other day.
 * Asked for after the screen is up: a slow or failed answer shows nothing.
 */
export class FestivalWishes extends Component {
    static template = "ebshel_festival_wish.FestivalWishes";

    // false on a screen that shows the person's photo already
    props = useProps({ photo: t.boolean().optional(true) });

    setup() {
        this.orm = useService("orm");
        this.state = proxy({ wishes: [] });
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
        });
    }
}

HomeMenu.components = { ...HomeMenu.components, FestivalWishes };
