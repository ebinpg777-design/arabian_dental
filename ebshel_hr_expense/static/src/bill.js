/** @odoo-module **/
// Part of ebshel_hr_expense. See LICENSE file for full copyright and licensing details.

import { _t } from "@web/core/l10n/translation";

// A bill is read, not printed: 1600 px on its long side keeps every figure legible
// and turns a 6 MB phone photo into a few hundred KB.
const BILL_SIDE = 1600;
const BILL_MAX = 8 * 1024 * 1024;

function readFile(file) {
    return new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result);
        reader.onerror = () => reject(reader.error);
        reader.readAsDataURL(file);
    });
}

function loadImage(url) {
    return new Promise((resolve, reject) => {
        const image = new Image();
        image.onload = () => resolve(image);
        image.onerror = () => reject(new Error("image"));
        image.src = url;
    });
}

/** A photo made small enough to send from a phone on mobile data. */
async function shrink(file) {
    const url = await readFile(file);
    if (!["image/jpeg", "image/png", "image/webp"].includes(file.type)) {
        return { url, mimetype: file.type };
    }
    try {
        const image = await loadImage(url);
        const scale = Math.min(1, BILL_SIDE / Math.max(image.width, image.height));
        if (scale === 1 && file.size < 600 * 1024) {
            return { url, mimetype: file.type };
        }
        const canvas = document.createElement("canvas");
        canvas.width = Math.round(image.width * scale);
        canvas.height = Math.round(image.height * scale);
        canvas.getContext("2d").drawImage(image, 0, 0, canvas.width, canvas.height);
        return { url: canvas.toDataURL("image/jpeg", 0.82), mimetype: "image/jpeg" };
    } catch {
        return { url, mimetype: file.type };
    }
}

/** {name, data (base64), mimetype, preview} of a file chosen, dropped or pasted;
 *  null, said to the user, when it is not a bill. */
export async function fileToBill(file, notification) {
    if (!file) {
        return null;
    }
    if (!(file.type.startsWith("image/") || file.type === "application/pdf")) {
        notification.add(_t("A bill is a photo or a PDF."), { type: "warning" });
        return null;
    }
    const { url, mimetype } = await shrink(file);
    const data = url.slice(url.indexOf(",") + 1);
    if (data.length * 0.75 > BILL_MAX) {
        notification.add(_t("The bill is larger than 8 MB: attach a smaller photo."), { type: "warning" });
        return null;
    }
    return { name: file.name || "bill.jpg", data, mimetype, preview: mimetype.startsWith("image/") ? url : "" };
}

/** What the server takes of it. */
export function billToSend(bill) {
    return bill ? { name: bill.name, data: bill.data, mimetype: bill.mimetype } : false;
}

/** The first file of a drop or a paste. */
export function fileOf(transfer) {
    return (transfer && transfer.files && transfer.files[0]) || null;
}
