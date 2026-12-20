# 機械選型與報價助手

客人傳來一台舊機的照片，店裡賣的是其他品牌。把照片和對話交給 Codex，先確認機器用途、規格與安裝限制，再從自家型錄找替代款。資料足夠就準備中英報價和商品圖，資料不足就先給一則能轉發的補問。

[English](README.md) · [選型資料格式](skills/mechanical-quote-assistant/references/catalog.md) · [自動回覆設定](skills/mechanical-quote-assistant/references/automation.md) · [店員轉傳](skills/mechanical-quote-assistant/references/whatsapp.md)

## 第一次使用

把以下文字貼給 Codex。已有同名 Skill 時先備份店內設定。

```text
$skill-installer 請安裝 https://github.com/oliver6704/mechanical-quote-assistant/tree/main/skills/mechanical-quote-assistant
```

也可下載程式，把 `skills/mechanical-quote-assistant` 資料夾複製到私人專案的 `.agents/skills/`，再開新對話。把店內商品表或型錄放在私人工作區，告訴 Codex 資料在哪裡。每家門市各用自己的資料和權限。

### 每天怎麼用

貼照片或客戶原文，選擇「機械選型報價」，或貼上這一句。

```text
$mechanical-quote-assistant 用我有賣的品牌找替代款，整理可以直接轉發的中英 WhatsApp 報價和電商圖。資料不夠就先幫我問客人，店內核對事項分開。
```

例如客人只說「兩匹，有沒有一樣的」，先辨識設備，詢問最能決定選型的條件。水泵要比對同一工作點的流量和揚程。馬達要確認轉速、軸、機座及安裝。不同牙口、法蘭或供電條件都可能影響安裝。

### 不用接 WhatsApp 也能試

下載儲存庫並在根目錄執行。需要 Python 3.10 以上，不必安裝額外套件。

```sh
python -B skills/mechanical-quote-assistant/scripts/quote.py --demo
python -B -m unittest discover -s tests
```

範例有三台虛構水泵。一台供電不合，一台只有兩個最大值，另一台有確認過的工作點。結果會顯示示範報價，兩台共 MYR 704.80。示範資料不可用於真實交易。

## 哪些可以自動處理

- **Codex 對話**可讀取照片、查資料、比對陌生機型和建立新圖。製圖需有可用的影像工具與正確參考照。
- **WhatsApp Business 自動模式**需另外接入 Cloud API。已核准的同款與跨品牌對照可自動回原對話，採用已驗收的無價商品圖。遇到未知機種、安裝疑問、過期價格或錯圖會補問或交給店員。
- **店員模式**可只回白名單內的店員，由店員自行轉發。與客人直接自動回覆分開運作。
- **隱私與費用**。商用前請查核平台條款及帳號資格。AI、主機、服務商和部分訊息可能另外收費。真實照片、電話、進貨資料、價表和金鑰都要保存在公開專案之外。

本專案採 [MIT 授權](LICENSE)。每家店須另行確認商品照片、商標、供應商文件與客戶資料的使用權限。
