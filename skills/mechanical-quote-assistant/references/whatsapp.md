# WhatsApp Cloud API：離線優先店員轉傳模式／Offline-first staff-forward mode

這是一次一檔的本機輔助程式，不是常駐服務、不是 Webhook receiver，也不會自行回覆。它只接受「可信接收器已驗過 Meta 簽章」後保存的 JSON。Meta 的 Webhook 可能重送，因此程式以訊息 ID 雜湊建立案件檔並拒絕重複；官方 Webhook 說明也要求接收端處理重送與去重。[Meta Webhooks](https://developers.facebook.com/docs/graph-api/webhooks/getting-started)

門市優先流程：店員把客人的文字或照片轉傳給機器人；原始 Webhook sender 必須在店員白名單。程式只把已核對的回覆文字／另選的 JPEG、PNG 實圖發回同一位原始店員，店員自行轉發給客人。它不從轉傳內容擷取電話，也不把客戶原文、型號、成本或內部備註拼進回覆。

Offline-first flow: a staff member forwards customer text or an image to the bot. The original webhook sender must be allowlisted. The helper sends reviewed text and an optional reviewed JPEG/PNG only back to that same staff sender. The staff member forwards it to the customer. It never extracts a number from forwarded content or appends internal data to the reply.

## 安全界線／Safety boundaries

- 只支援一個 text 或 image webhook message。傳入 JSON 的簽章必須由可信接收器先驗；`--trusted-webhook` 只是操作人確認，程式不會驗簽。
- `--staff-forward` 必須有本機每行一個 E.164 店員號碼的白名單檔，或 `WHATSAPP_STAFF_ALLOWLIST`（逗號分隔）。非白名單原始 sender 不建立案件，因此不能下載或傳送。
- 預設為 dry-run，只輸出不含電話、客戶原文或 token 的雜湊／長度預覽。私密案件檔會保存原文與原始 sender，應放在受限資料夾，勿提交 Git。
- `send` 只讀人員核對後另存的文字檔；入站案件內容不會自動成為出站文字。圖片也必須另以 `--media-file` 明確指定，不能自動轉傳客戶入站照片。
- 實送需同時指定 `--send` 及 dry-run 產出的 `recipient_sha256`、`confirmation_summary`。時間窗固定從已驗簽 Webhook 的 timestamp 加 24 小時計算，不能由命令自行延長；已成功案件會被帳本拒絕重送。
- 逾時、HTTP／網路結果未知時不會自動重試；帳本記作 `unknown`。先到 Meta 後台／狀態 Webhook 人工確認，再用明確的 `--retry-unknown` 決定是否重送。圖片上傳成功但訊息尚未確認時會保留 media ID，重試不重傳圖片。
- token 只讀 `WHATSAPP_ACCESS_TOKEN` 環境變數；電話號碼 ID 只讀 `WHATSAPP_PHONE_NUMBER_ID`。程式只建立 `https://graph.facebook.com/vNN.N/...` 端點，下載連結只接受 Meta 的 `https://lookaside.fbsbx.com/...`。

Meta Cloud API 的 Messages endpoint 使用商業電話號碼 ID，官方概覽可參考 [WhatsApp Business Platform](https://developers.facebook.com/documentation/business-messaging/whatsapp/overview)。實際允許的對話窗口、模板與帳號權限仍由 Meta 帳號規則決定；程式僅以 Webhook timestamp 的 24 小時上限做保守操作限制。

## 最小命令／Minimal commands

以下皆為相對路徑示例，請把 `private/` 排除於版本控制。請用 Python 3.10+。

1. 先由可信接收器驗簽並保存單一 Webhook JSON，再建立私密案件。白名單可放在 `private/staff-allowlist.txt`（一行一個店員 E.164 號碼），或先設定 `WHATSAPP_STAFF_ALLOWLIST`。

```powershell
python -B skills/mechanical-quote-assistant/scripts/whatsapp.py ingest --trusted-webhook --staff-forward --staff-allowlist-file private/staff-allowlist.txt --webhook private/verified-webhook.json --cases-dir private/cases
```

2. 若案件是圖片，才明確下載到私密目錄，供人工／Codex 看圖。此步不會傳圖或回覆。

```powershell
$env:WHATSAPP_ACCESS_TOKEN = '<set-in-your-shell-only>'
python -B skills/mechanical-quote-assistant/scripts/whatsapp.py download-image --case private/cases/case-<id>.json --media-dir private/inbound-images --api-version v<current>
```

3. 人工核對後，另存乾淨客戶文案到 `private/reviewed-reply.txt`，先產生不發送的預覽。可選圖片必須是另行核對的 JPEG／PNG；程式不會使用入站原圖。

```powershell
python -B skills/mechanical-quote-assistant/scripts/whatsapp.py send --case-file private/cases/case-<id>.json --text-file private/reviewed-reply.txt --media-file private/approved-image.png --receipt-dir private/receipts --api-version v<current>
```

4. 讀取 dry-run 的 `recipient_sha256`、`confirmation_summary`，確認文字檔與圖片預覽無誤，再明確實送。不要把 token 寫入檔案、Git 或命令記錄。

```powershell
$env:WHATSAPP_ACCESS_TOKEN = '<set-in-your-shell-only>'
$env:WHATSAPP_PHONE_NUMBER_ID = '<set-in-your-shell-only>'
python -B skills/mechanical-quote-assistant/scripts/whatsapp.py send --case-file private/cases/case-<id>.json --text-file private/reviewed-reply.txt --media-file private/approved-image.png --receipt-dir private/receipts --api-version v<current> --send --confirm-recipient-sha256 <dry-run-recipient_sha256> --confirm-summary <dry-run-confirmation_summary>
```

English: replace the placeholders only after reviewing the local text/image. The command sends only to the allowlisted original staff sender stored in the case. It refuses sending after 24 hours from the trusted webhook timestamp; it does not offer an operator-controlled extension.

## 限制／Limits

- 不處理群組、語音、文件、多則批次 Webhook、模板、目錄訊息或狀態 Webhook。
- 不提供對外部署、常駐 receiver、排程、聯絡人同步或多租戶功能。
- 不會自動判斷型號、價格、庫存、保固或可傳送性；這些應由主 Skill 的資料查證與人工核對流程處理。
- 實送後的 API 成功回應不等同客戶已讀或店員已轉發；需以既有 Meta 狀態通知／人工流程確認。
