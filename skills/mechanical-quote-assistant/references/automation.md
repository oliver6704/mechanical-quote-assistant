# Direct replies to customers · 客人直接詢價

Use this optional service when customers message a business number directly. The Codex skill also works without a server. Installing it starts nothing.

## Boundaries

A signed inbound message is queued once. A local matcher handles a complete product request. Optional AI reads less structured enquiries or a photo. Only a preapproved rule can produce a price. A checked product card is uploaded and the quote becomes its caption. The recipient always comes from the inbound sender. The system asks for clarification, pauses for staff or ignores unrelated traffic when a decision is unsafe.

This version handles individual text and image messages one at a time. It does not merge an album, reconstruct a long chat, generate fresh artwork inside a webhook or discover a new cross-brand equivalent unattended. A bare photo can lead to a question about the exact model or a replacement. The customer can answer with the full brand and model. For new equivalents, use Codex to inspect sources and approve the case first.

## 1. Set up one private shop

1. Copy [shop.json](../examples/shop.json) and [catalog.json](../examples/catalog.json) to a restricted folder outside this repository. Replace **all** fictional data. Keep one shop, one phone number, one worker and one permanent live state directory per deployment. The included examples have automation and rule approval disabled and prices expired.
2. Use a current [checked catalogue and offer](catalog.md). For direct enquiries set the inbound rule's `intent` to `quote`, with the same brand and model in the rule, case and offer. For `replace`, record the old brand and model in the rule. The case contains verified requirements and the proposed stocked product. Approve `equivalenceVerified` only if the named original and its variant are unambiguous and the rule applies without further site assumptions. Otherwise keep manual review. Never use a customer-specific price in a public rule.
3. Set `approved` only after checking every customer-visible field, price date and source. Use one unit for automatic enquiries. Refresh approvals when documents or prices change. Neither AI nor a customer can approve rules.
4. For an image rule, set `allowTextOnly` to false. Add `image` as a path relative to the shop configuration, `imageFor` as the offered brand/model object and `sha256` as the lowercase hash of the approved JPEG or PNG up to 5 MB. Set the same nonempty `artworkVersion` on the shop and the rule. Changing the shop version blocks retired designs. To get a file hash run `python -c "import hashlib,pathlib; print(hashlib.sha256(pathlib.Path('product.png').read_bytes()).hexdigest())"`. Never point at a customer upload. Text-only is an explicit per-rule option.
5. Enter your Cloud API phone number ID as the string `businessPhoneId`. For a local simulation, use a fictional numeric ID and a test-only secret. Set `self_numbers` to a list of your own sender numbers (digits only). Keep API credentials in a secret manager or environment.

## 2. Run a preview

With Python 3.10+ from the repository root, set `META_APP_SECRET`, `WHATSAPP_VERIFY_TOKEN` and `WHATSAPP_PHONE_NUMBER_ID` in the process environment. Use matching test values for simulations. Run

```sh
python -B skills/mechanical-quote-assistant/scripts/receiver.py --config /private/shop.json --state /private/preview
```

The listener binds to `127.0.0.1:8765/webhook`. The default mode writes local preview files. It never contacts Meta or OpenAI. For a fully offline signed request and duplicate-event exercise run `python -B -m unittest discover -s tests -p test_receiver.py`. For a simulated photo, approved cross-brand offer, media upload and reply run `python -B -m unittest discover -s tests -p test_auto_reply.py`. The providers are simulated. There are no bundled accounts.

## 3. Before operating live

- Verify your business number and platform eligibility. Existing Business app users may qualify for [coexistence](https://developers.facebook.com/documentation/business-messaging/whatsapp/embedded-signup/onboarding-business-app-users). Review the [Business Solution Terms](https://www.whatsapp.com/legal/business-solution-terms/) including AI provider restrictions and the [messaging policy](https://business.whatsapp.com/policy). A dedicated shop workflow does not by itself establish permission to sell a WhatsApp AI service.
- Terminate HTTPS at a managed reverse proxy. Expose only the verified webhook route. Bound request size, timeouts and request rates. Configure a valid verification token and subscribe to messages. Do not operate a second responder on the same number. Start with a dedicated test business number. Validate staff handoff, privacy notices, opt-out, costs, approvals, delivery status monitoring and the right to process photos.
- Set `WHATSAPP_ACCESS_TOKEN` and `WHATSAPP_API_VERSION` (the current version assigned to your app, including the v). Set `useAI` only if authorised to send customer text and photos to the [OpenAI Responses API](https://developers.openai.com/api/docs/guides/images-vision). Set `OPENAI_API_KEY` and `OPENAI_MODEL` to a model supporting images and structured outputs. The request uses `store: false`. Check your provider's data controls independently. The default `allowAIIdentity: false` asks customers to confirm AI-read identities. Enabling it permits a clear, single AI identification to trigger an approved rule, with residual recognition risk. Test representative messages before opting in.
- With standing authority to send and an isolated pilot number, set `automation` to true and launch the command above with a separate `--state /private/live` and `--live`. Both controls must be present. **This can send real messages and incur charges.** Never switch a preview state directory to live or delete a live state database to retry events.
- Stop the process to disable it. Changing `automation` to false stops new outgoing actions on the next processed event. Check any in-flight message at the provider. The service sends no templates or unsolicited campaigns. It refuses events older than the [24-hour service window](https://developers.facebook.com/documentation/business-messaging/whatsapp/pricing).

## 4. Operations and privacy

SQLite in the state folder stores inbound text, sender, media IDs, timestamps and processing outcomes. A separate chat file tracks opt-out, handoff and possible pending delivery by hashed sender. Treat hashes as private too. Restrict access, encrypt storage, set retention and deletion procedures, and never put state in source control. Transient inbound photos are downloaded to temporary local storage for configured extraction.

Monitor the business inbox and the private `messages` table in `receiver.sqlite3`. Staff must handle manual, failed, abandoned, pending and unknown cases. Handoff pauses the chat for 24 hours, and opt-out blocks it indefinitely. API acceptance does not prove delivery. If a send is uncertain, inspect provider records before any manual action. No automatic retry is performed. The service does not track manual staff intervention through app echoes. Stop automation when taking over conversations that are not already paused.

## 門市操作摘要

先用假資料測試。再由店內人員整理常用商品、核准售價、跨品牌替代條件與無價商品圖。正式使用須另有 Meta 帳號、可接收簽章的 HTTPS 網址與持續開機的主機。已核准的項目可回覆原寄件人。缺資料時先補問，無法判定就交給店員。更換製圖提示詞後要更新圖片版本，防止舊圖送出。啟用 AI 前，須確認客人資料可以交給相應服務處理。
