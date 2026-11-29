# Security policy

## Static application and supply-chain design

The offline browser application runs entirely client-side with zero external network requests at runtime.

- **Vendored dependencies:** Paper Design System stylesheets, scripts, SVG icons, and WOFF2 fonts are vendored under `web/vendor/paper/` with a SHA-256 `manifest.json`. Every build verifies each vendored file hash before copying it into `dist/`.
- **DOM output sanitisation:** All transcribed 1673 strings, headwords, glosses, cross-references, and URLs are escaped via `escapeHtml()` before insertion into the DOM.
- **Spreadsheet formula-injection defence:** `clean_excel_str()` in `src/build_excel_workbook.py` neutralises leading `=`, `+`, `-`, and `@` characters and strips ASCII control characters before writing cells.
- **Release verification:** Every GitHub Release includes `SHA256SUMS.txt` covering all packaged archives so users can verify download integrity locally (`shasum -a 256 -c SHA256SUMS.txt`).

## Reporting a vulnerability

If you identify a security issue in the browser application, build scripts, or CI workflows, please open a private security advisory on GitHub (<https://github.com/haberlah/cotgrave-sherwood-1673/security/advisories/new>) rather than filing a public issue. Reports are reviewed and patched on a best-effort basis.
