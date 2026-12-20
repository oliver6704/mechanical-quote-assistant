# Mechanical Quote Assistant

**Turn a machine photo into a useful sales reply.** A Codex skill for machinery dealers, with optional local tools for repeatable catalogue checks and WhatsApp Business automation.

[繁體中文](README.zh-TW.md) · [Selection guide](skills/mechanical-quote-assistant/references/catalog.md) · [Direct replies](skills/mechanical-quote-assistant/references/automation.md) · [Staff forwarding](skills/mechanical-quote-assistant/references/whatsapp.md)

> A customer sends a worn pump plate. You sell a different brand. The assistant checks the machine type, supply, connections and required duty against your catalogue. It returns a short question when information is missing, or a proposed replacement with verified specifications and a customer price. Staff notes stay separate.

## Try it

In Codex, ask the skill installer to install the folder below. Review code before running it. If you have an older version, back up your local instructions first.

```text
$skill-installer install https://github.com/oliver6704/mechanical-quote-assistant/tree/main/skills/mechanical-quote-assistant
```

Alternatively copy [the skill directory](skills/mechanical-quote-assistant) into your private project's `.agents/skills/` and open a new session. Point Codex at your own approved catalogue or a source document. Attach a photo or paste an enquiry.

```text
$mechanical-quote-assistant Can we replace this pump using a brand we carry?
Give me the customer reply in English and Chinese. Keep fit checks separate.
```

No account or third-party Python package is needed for the offline demo. From a local copy of this repository with Python 3.10+ run

```sh
python -B skills/mechanical-quote-assistant/scripts/quote.py --demo
python -B -m unittest discover -s tests
```

The fictional example screens three pumps. One has a conflicting supply. One lists separate maxima without the required operating point. The remaining candidate produces a two-unit draft totalling MYR 704.80. Demo prices are illustrative only.

## Choose a workflow

| Mode | What runs | When people step in |
| --- | --- | --- |
| Interactive Codex | Read photos and enquiries, inspect sources, compare alternatives and prepare bilingual copy. Use the host's image tool for a verified product advertisement. | Missing facts, ambiguous variants, product approvals and exceptions. |
| Local Python | Match exact models, filter JSON or CSV, check pump and motor requirements, calculate totals and export a customer-only text file. | Validate source data, suitability, commercial terms and image accuracy. |
| Direct WhatsApp | Verify signed webhooks, queue events, optionally extract the enquiry with a vision model and send a preapproved quote with a checked card to the original sender. | Configure Cloud API, approve product rules and handle exceptions. Off by default. |
| Staff inbox | Allowlisted staff forward an enquiry. A separate helper prepares and optionally returns the reviewed response to that employee. | Staff control final forwarding. |

Automatic replies require a configured private product list and exact approval rules. The receiver never invents a replacement, creates an unreviewed image or promises stock. A new or uncertain model can be reviewed interactively before joining the approved list. The bundled Python demo alone does not perform OCR or sign you into WhatsApp.

## Privacy and operations

Keep real catalogues, prices, phone numbers, customer images, cases, approvals, secrets and local databases outside the checkout. Never put secrets in a prompt. The [automation guide](skills/mechanical-quote-assistant/references/automation.md) describes storage, external processing, limitations, setup and stop controls. External accounts, hosting, AI inference and messaging services may carry charges. This project provides no hosted service or approval from Meta. Verify applicable policies before connecting a number.

## Related work

These projects illustrate complementary approaches. The implementation here is independent.

- [Nameplate OCR Export](https://github.com/darj333/nameplate_ocr) separates extraction from correction.
- [Electronic Parts Finder MCP](https://github.com/controlguy-ys/electronic-parts-finder-mcp) uses candidate comparisons and physical verification checklists.
- [PumpSizer](https://github.com/aks498-cmyk/pumpsizer) explores selection at a specified operating point.
- [Meta's WhatsApp API examples](https://github.com/fbsamples/whatsapp-api-examples) cover webhooks and signature validation.

## License

[MIT](LICENSE). Each shop is responsible for rights to its own documents, photos, branding and data.
