# Fonts

Served from the site itself, so a page does not wait on another host for its type.

| File | Family | Covers |
| --- | --- | --- |
| `sora-latin.woff2`, `sora-latin-ext.woff2` | Sora (variable, weights 500-700 used) | headlines and numbers |
| `manrope-latin.woff2`, `manrope-latin-ext.woff2` | Manrope (variable, weights 400-700 used) | everything else |

Both families are published under the SIL Open Font License 1.1
(https://openfontlicense.org), which allows bundling and redistribution with software.
Sora: https://github.com/sora-xor/sora-font - Manrope: https://github.com/sharanda/manrope

The `-ext` files hold the less common Latin letters; a browser only fetches one when a
page actually uses such a letter (see the `unicode-range` in `scss/site.scss`).
