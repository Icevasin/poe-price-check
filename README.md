# PoE Price Check

ตัวช่วยเช็คราคา currency / รางวัล / alloy ของ **Path of Exile 2** — อ่านรายการของบนหน้าจอ
ด้วย OCR แล้วโชว์ราคาจาก poe.ninja ทับไว้ข้าง ๆ ของแต่ละชิ้น

- **price core** (ดึงราคา + fuzzy match): ไม่มี dependency เลย ใช้ stdlib ล้วน
- **OCR** (อ่านหน้าจอ): จับภาพด้วย ctypes + ใช้ **Windows OCR ในตัว Windows** (ไม่ต้องลง engine แยก)
- **overlay**: tkinter + ctypes — โปร่งแสง คลิกทะลุ มี hotkey + หน้า Settings

> 🔒 ปลอดภัยทั้งต่อเครื่องและต่อบัญชีเกม — อ่าน [SECURITY.md](SECURITY.md)
> (อ่านหน้าจออย่างเดียว ไม่ยุ่งกับหน่วยความจำ/ไฟล์/เครือข่ายของเกม)

[![Support on YouTube](https://img.shields.io/badge/❤_Support-Join_Nokranger_on_YouTube-red?logo=youtube&logoColor=white)](https://www.youtube.com/c/NokrangerChannel/join)

ของฟรี 100% — ถ้าชอบและอยากสนับสนุนการพัฒนา **สมัครสมาชิกช่อง [Nokranger บน YouTube](https://www.youtube.com/c/NokrangerChannel/join)** ได้ (ไม่บังคับ ทุกฟีเจอร์ใช้ได้ฟรีเสมอ) 🙏

---

## ภาพตัวอย่าง (Screenshots)

ราคาโผล่ข้างของแต่ละชิ้น — กด **F6** สลับหน่วยเงินได้สด ๆ:

| divine | exalted | chaos |
|:---:|:---:|:---:|
| ![divine](docs/divine.png) | ![exalted](docs/exalt.png) | ![chaos](docs/chaos.png) |

ใช้ได้กับหลาย panel — Runeshape Combinations, ช่องเก็บของ, Currency Exchange ฯลฯ
(ขอแค่ OCR อ่านชื่อไอเทมออก + ไอเทมอยู่ในหมวดที่ดึง ก็ตีราคาได้):

| Expedition | ช่องเก็บของ | Currency Exchange |
|:---:|:---:|:---:|
| ![expedition](docs/expedition.png) | ![bag](docs/bag.png) | ![exchange](docs/exchange.png) |

หน้าตั้งค่า (กด F8) — เลือกลีก / หน่วยเงิน / ปุ่มลัด / ความทึบ / ปิดโปรแกรม:

![settings](docs/setting.png)

**ใหม่ (v0.1.6) — เช็คข่าวลือ Expedition (Island Rumours):** เอาเมาส์ชี้ **Expedition Logbook**
ให้ข่าวลือโชว์ → กด **F9** → ตารางบอกว่าแต่ละข่าวลือไป **แมพไหน / มอดเด่นอะไร / เทียร์ความคุ้ม**
(สีตามเทียร์ S–F) รองรับครบทั้ง 19 ข่าวลือ:

![expedition rumours](docs/rumours.png)

---

# วิธีใช้งาน — เลือกได้ 2 แบบ

> ⚠️ **ก่อนใช้ทุกแบบ:** ตั้งเกมเป็นโหมด **Windowed** หรือ **Borderless** (ห้าม Exclusive Fullscreen)
> ไม่งั้นจับภาพหน้าจอไม่ได้ (ได้จอดำ) และ overlay จะไม่ขึ้น

### ⚡ วิธีใช้แบบเร็ว (4 ขั้นตอน)
1. ตั้งเกมเป็น **Windowed / Borderless**
2. เปิดโปรแกรม รอมุมซ้ายบนขึ้น **"พร้อม! ได้ราคา…"**
3. ในเกมเปิดหน้าต่างของ / ค่าเงิน / รางวัล
4. กด **F9** → ราคาโผล่ข้างของ (กดอีกครั้ง = ซ่อน) · **F6** สลับหน่วยเงิน · **F8** ตั้งค่า

> 💡 ในโปรแกรมมีปุ่ม **"📖 วิธีใช้งาน"** (กด F8 → ปุ่มบนสุด) อธิบายเป็นภาษาไทยให้ในตัว

## แบบที่ 1 — ไฟล์ .exe (ง่ายสุด สำหรับผู้ใช้ทั่วไป)

เหมาะกับคนที่อยากใช้เลย ไม่ต้องลงอะไร

1. โหลด **zip** จากหน้า [Releases](https://github.com/nokranger/poe-price-check/releases/latest) → แตก zip → เปิด `PoE Price Check.exe` ข้างใน
   - ไฟล์ใน Releases **build อัตโนมัติบน GitHub Actions จากซอร์สโค้ดตรง ๆ** (ไม่ได้ build บนเครื่องส่วนตัว)
     พร้อม attestation พิสูจน์ได้ว่าตรงกับซอร์ส: `gh attestation verify <ไฟล์ zip> --repo nokranger/poe-price-check`
2. **ดับเบิลคลิก** เปิดได้เลย — ไม่ต้องลง Python, ไม่มีหน้าต่าง cmd
   - ครั้งแรก Windows SmartScreen อาจเตือน "Unknown publisher" → กด **More info → Run anyway**
   - แอนตี้ไวรัสบางตัวอาจเตือน (false positive ของไฟล์ PyInstaller ที่ไม่ได้เซ็น) → อนุญาตได้
3. เข้าเกม เปิดหน้าต่างของ/ค่าเงิน แล้วกด **F9** ราคาจะโผล่ข้างของแต่ละชิ้น

## แบบที่ 2 — รันจาก source (สำหรับสายเทค / อยากตรวจสอบโค้ดเอง)

เหมาะกับคนที่อยากอ่าน/แก้โค้ด หรือไม่อยากเชื่อใจไฟล์ .exe ของคนอื่น

**สิ่งที่ต้องมี:** Windows 10/11 + Python 3.13

```bash
# 1. โหลดโค้ด (git clone หรือ Download ZIP จาก GitHub)
git clone <repo-url>
cd POE

# 2. ติดตั้ง dependency (winrt สำหรับ OCR — price core เฉย ๆ ไม่ต้องลงอะไร)
py -m pip install -r requirements.txt

# 3. เปิดโปรแกรมเต็ม (overlay)
py run.py
```

รันจาก source ได้ **เครื่องมือ terminal เพิ่ม** ที่ exe ไม่มี:

```bash
# เช็คราคาในเทอร์มินัลล้วน (ไม่ต้องเปิด overlay)
py -m poe_price "Conquerors of Wraeclast" -s "Divine Orb"
py -m poe_price "Conquerors of Wraeclast" --top 20          # โชว์ 20 อันดับแพงสุด

# จับภาพหน้าจอ -> อ่านราคา แสดงใน terminal
py -m poe_price.scan "Conquerors of Wraeclast"

# ทดสอบว่า OCR ใช้ได้
py run.py --selftest        # ต้องขึ้น "SELFTEST OK"
```

### build เป็น .exe เอง (จาก source)

อยากได้ .exe ไว้ใช้/แจกเอง — **ดับเบิลคลิก [`build.bat`](build.bat)** (หรือคำสั่งข้างล่าง)
ได้ไฟล์ `dist\PoE Price Check.exe`

```bash
py -m pip install pyinstaller
py -m PyInstaller --onefile --windowed --name "PoE Price Check" ^
  --add-data "img;img" --collect-all winrt --collect-submodules poe_price run.py
```

- `--windowed` = ไม่มีหน้าต่าง cmd (log ไปที่ `%LOCALAPPDATA%\PoePriceHelper\log.txt`)
- สแกน F9 ช้า/ราคาไม่ขึ้น? ดู `%LOCALAPPDATA%\PoePriceHelper\last_scan.txt` — บรรทัดแรกบอกเวลาแต่ละขั้น (จับภาพ / OCR / จับคู่ราคา) และขั้นที่ช้าสุด ตามด้วยสิ่งที่ OCR อ่านได้และจับคู่กับอะไร
- `--collect-all winrt` = ฝัง Windows OCR binding (จำเป็น ไม่งั้น OCR พังในไฟล์ .exe)
- build จาก `run.py` (ไม่ใช่ `poe_price/app.py` ตรง ๆ — ไม่งั้น relative import พัง)

**โดน antivirus เตือน?** เป็น false positive ของ PyInstaller (ไฟล์ใหม่ + ไม่ได้เซ็น) ลดได้โดย
ใช้ **[`build-onedir.bat`](build-onedir.bat)** แทน — build แบบ `--onedir` แล้ว zip (`dist\PoE-Price-Check.zip`)
โดนแฟลกน้อยกว่า `--onefile` มาก (เพราะไม่แตกไฟล์ลง temp ตอนรัน) + สร้าง SHA256 ให้ผู้ใช้ตรวจสอบด้วย.
แก้เพิ่ม: รายงาน false positive ที่ microsoft.com/wdsi/filesubmission, หรือเซ็นโค้ดฟรีผ่าน SignPath (OSS)

---

# ปุ่มลัด & การตั้งค่า

| ปุ่ม | ทำอะไร |
|------|--------|
| **F9** | แสดง/ซ่อนราคา (อ่านครั้งเดียว ค้างไว้ ไม่กะพริบ — เลื่อน/เปลี่ยนของแล้วกด F9 ใหม่) |
| **F6** | สลับหน่วยเงิน: divine → exalted → chaos |
| **F8** | เปิดหน้า **ตั้งค่า** (ลีก / หน่วยเงิน / ปุ่มลัด / ความทึบ / ดึงราคาใหม่) |
| **Ctrl+Alt+Q** | ออก |

> F9/F6 เปลี่ยนได้ในหน้า Settings (F8 ตายตัว). สแกน **ทั้งจอ** เสมอ ไม่ต้องเลือกพื้นที่

**สแกนอัตโนมัติ (ทดลอง, ปิดไว้ก่อน):** ติ๊กใน F8 → ฟีเจอร์ แล้ว **F9 = เปิด/ปิดโหมดนี้** แทนการสแกนครั้งเดียว.
โปรแกรมจะเหลือบดูจอทุก ~0.5 วินาทีแบบเบา ๆ (ไม่ OCR) และสแกนเต็มใหม่เองเมื่อของบนจอเปลี่ยนแล้วนิ่ง
(เช่น เปิด stash, เลื่อนแท็บ) — ระหว่างเดินหรือจอขยับตลอดจะไม่สแกน และซ่อนป้ายเก่าเมื่อเปลี่ยนฉาก.
ทำงานเฉพาะตอนหน้าต่างเกมอยู่หน้าสุด. กินเครื่องมากกว่ากด F9 เอง และป้ายจะตามหลังจอ ~1–2 วินาที

**ข้าม tooltip:** ตอนสแกน ถ้าเจอ tooltip ของไอเทม (มีบรรทัดอย่าง `Stack Size:` / `Requires:` / `Item Level:`)
จะตีราคาแค่ชื่อหัว tooltip ส่วนข้อความในตัว tooltip และชื่อของที่ถูก tooltip บังครึ่ง ๆ จะถูกข้าม
(ใน `last_scan.txt` ขึ้นว่า "ข้าม (อยู่ใน/ถูกบังด้วย tooltip)")

**ราคา (cache):** ดึงอัตโนมัติตั้งแต่ **เปิดโปรแกรม** — รอ status มุมซ้ายบนขึ้น
**"พร้อม! ได้ราคา N รายการ"** สักครู่ (ครั้งแรกใช้เวลานิดนึง) จากนั้นรีเฟรชเองเบื้องหลัง
ตามรอบอัปเดตของ poe.ninja (ดึงใหม่ตอน cache ของแต่ละหมวดหมดอายุ, ไม่บอกอายุ = ทุก 30 นาที)
→ **ปกติไม่ต้องกด refresh เอง**

ต้องกด refresh เองเฉพาะตอน: status ขึ้น **"ดึงราคาไม่ได้"** (เน็ตมีปัญหาตอนเปิด) หรืออยาก
ได้ราคาล่าสุดทันทีไม่รอรอบถัดไป → กด **F8 → "ดึงราคาใหม่ตอนนี้"** → กด F9 อ่านใหม่

**ลีก:** ดีฟอลต์ "Conquerors of Wraeclast". ลีกเปลี่ยนเมื่อไหร่ ไปเลือกในหน้า Settings (F8) ได้เลย
**ไม่ต้องโหลดโปรแกรมใหม่** — รายชื่อลีกในดรอปดาวน์ดึงจาก poe.ninja อัตโนมัติ
(พิมพ์ชื่อเองก็ยังได้ ถ้าอยากใส่ลีกที่ไม่อยู่ในรายการ)

## หมวดที่เช็คราคาได้ (14 หมวด)

Currency · Fragments · Uncut Gems · Lineage Support Gems · Essences · Soul Cores ·
Idols · Runes · Expedition · **Verisium** (รวม Alloy) · **Omens** · **Abyssal Bones** ·
**Breach Catalysts** · **Liquid Emotions**

> ของในหมวดพวกนี้ ถ้า OCR อ่านชื่อออก = เช็คราคาได้

### เช็คราคาทีละชิ้นด้วย Ctrl+C

ชี้เมาส์ที่ไอเทมในเกมแล้วกด **Ctrl+C** (ฟีเจอร์คัดลอกข้อความไอเทมของเกมเอง) — ราคาโผล่เป็น
popup ข้างเมาส์ ~10 วินาที พร้อมแนวโน้มราคา (▲ ขึ้น / ▼ ลง กี่ % ใน 7 วันล่าสุด; ลีกเพิ่งเปิด
= เท่าที่มีข้อมูล) และจำนวนที่ลงขาย (unique/tablet) หรือวอลุ่มซื้อขาย (currency) ไว้ดูว่าราคาเชื่อได้แค่ไหน. แม่นกว่าการสแกน F9 เพราะได้ rarity / base / จำนวนกอง / เลเวลเจม
แบบเป๊ะ ไม่ต้องพึ่ง OCR: currency (คูณจำนวนในกอง), unique (ปักตาม base จริง; ยังไม่ identify =
ช่วงราคา unique บน base นั้น), precursor tablet (ตาม rarity จริง), uncut gem (ตามเลเวล).
โปรแกรมแค่ **อ่าน** clipboard ไม่กดปุ่มแทน — ปิดได้ในหน้าตั้งค่า (F8)

#### ราคาราย mod ของ Tablet (เปิดเองใน Settings)

ติ๊ก **"ใช้ Trade ของ pathofexile.com"** ในหน้าตั้งค่า แล้วกด Ctrl+C บน precursor tablet แบบ magic/rare
— popup จะทยอยโชว์ราคา **ทั้งชิ้น (mod ครบชุดนี้)** และ **ทีละ mod** โดยถาม Trade API ทางการของ GGG
(pathofexile.com): ค่ากลางของรายการที่ถูกสุด ≤10 รายการ (ตัวเลขในวงเล็บ = จำนวนรายการที่ใช้คิด).
ปิดไว้เป็นค่าเริ่มต้นเพราะต้องคุยกับเว็บที่ 2 — trade จำกัดจำนวนคำขอเข้ม ถ้าโดนจำกัด โปรแกรมจะหยุดถาม
แล้วบอกว่าให้รอกี่วินาที (ผลเดิม cache ไว้ 1 ชั่วโมง). mod ที่ไม่รู้จักขึ้น "ไม่รู้จัก mod"

### Unique และ Tablet

**Unique:** Weapons · Armours · Accessories · Jewels · Flasks · Charms · Unique Tablets
**Precursor Tablets:** แยกราคาตาม rarity (Normal / Magic / Rare)

- unique ชื่อเดียวมีได้หลาย base ราคาต่างกันมาก (เช่น Treefingers ปกติ ~0.3 div แต่แบบ
  Runemastered ~60 div) — ถ้า OCR เห็นบรรทัด base ใต้ชื่อ (หัว tooltip) จะปักราคาตาม base ให้
  ถ้าไม่เห็น จะใช้แบบที่ลงขายมากสุดแล้วขึ้น **~** นำหน้า (= ราคาประมาณ, สีอ่อนลง)
- ขึ้น **~** ด้วยถ้าของลงขายบน poe.ninja น้อยกว่า 3 ชิ้น (ราคาเชื่อถือได้น้อย)
- tablet ที่เห็นแค่ชื่อ base (บอก rarity ไม่ได้) โชว์เป็น **ช่วงราคา** เช่น `0.17–0.46`;
  ชื่อแบบ magic (มีคำนำหน้า/ต่อท้าย) โชว์ราคา Magic
- ไม่รวมของ corrupted · **ยังไม่รองรับ:** Atziri's Temple, เจมตัด (Gems), ของ rare ทั่วไป

### ข้อความค้นหา stash (F8 → "🔎 ค้นหา stash")

ตั้งเงื่อนไข waystone (tier, Item Rarity / Pack Size / Monster Rarity ขั้นต่ำ, corrupted, mod ที่ต้องมี/ห้ามมี)
→ กด **คัดลอก** → ในเกมกด Ctrl+F ที่ stash/กระเป๋า แล้ววาง — เกมจะไฮไลต์ชิ้นที่ตรง.
โปรแกรมแค่คัดลอกข้อความลง clipboard ตอนคุณกดปุ่ม ไม่วาง/พิมพ์เข้าเกมให้.
ใช้กับเกมภาษาอังกฤษ · ยาวได้ไม่เกิน 250 ตัวอักษร (เกินจะเตือนและกดคัดลอกไม่ได้)

### ตลาด & เทรดสมมติ (F8 → "📈 ตลาด & เทรดสมมติ")

ไว้ศึกษาตลาด currency ก่อนลงของจริง — **ไม่ซื้อขายแทน ไม่แตะเกม** แค่ดูข้อมูลกับจดราคาในเครื่อง

- **สรุปตลาด:** currency เรียงตาม ขึ้นแรง / ลงแรง (7 วันจาก poe.ninja) · วอลุ่มสูงสุด ·
  ขึ้นแรง 24 ชม. · ต่ำกว่าค่าเฉลี่ย 7 วัน — ตัดของวอลุ่มต่ำออกได้ (ค่าเริ่มต้น < 20 div/วัน: ราคา
  เชื่อได้น้อยและขายออกยาก). ดับเบิลคลิกแถว = ไปเทรดสมมติ
- **ประวัติราคาในเครื่อง:** บันทึกราคาทุกครั้งที่ดึงได้ชุดใหม่ เก็บ 30 วัน ที่
  `%LOCALAPPDATA%\PoePriceHelper\history\` (ไม่ส่งไปไหน) — ใช้คิด 24 ชม. / เทียบค่าเฉลี่ย
  ซึ่งต้อง **เปิดโปรแกรมทิ้งไว้** สักพักถึงจะมีข้อมูล
- **เทรดสมมติ:** เลือก currency + จำนวน → "ซื้อสมมติ" ที่ราคาตอนนั้น แล้วดูกำไร/ขาดทุน
  **เทียบถือ divine** (บวก = ดีกว่าถือ divine เฉย ๆ) และ **เทียบถือ exalted**; "ขายสมมติ" = ล็อกผล
  (เก็บที่ `%LOCALAPPDATA%\PoePriceHelper\paper_trades.json`)
- ข้อควรรู้: % ทุกตัววัดเป็น divine · เป็นข้อมูลในอดีต **ไม่ใช่คำทำนาย** (ช่วงเปิดลีกของคราฟต์มัก
  พุ่งแล้วร่วง) · ใช้ราคากลาง poe.ninja **ยังไม่หักส่วนต่างซื้อ-ขาย** ใน Currency Exchange ของเกม

#### ราคาซื้อขายจริงจาก Currency Exchange (ต้องติ๊ก "ใช้ Trade ของ pathofexile.com")

ราคาของ poe.ninja เป็น **ราคากลาง** — ใน Currency Exchange ของเกม ราคาที่ **ซื้อได้ทันที** แพงกว่า
ราคาที่ **ขายได้ทันที** เสมอ ส่วนต่างนี้คือต้นทุนจริงของการเทรด (ซื้อแล้วขายคืนทันทีจะขาดทุนเท่านี้)

- เลือกแถวในสรุปตลาด → **"💱 ราคาซื้อขายจริง"** → โชว์ราคาซื้อได้ทันที / ขายได้ทันที (ในหน่วยที่คนแลก
  กันมากสุด เช่น exalted) + จำนวนของใน 5 รายการแรก + ส่วนต่าง % เทียบราคากลาง poe.ninja
- เทรดสมมติ: ติ๊ก **"ใช้ราคาซื้อขายจริงจาก Exchange"** → ซื้อที่ราคาซื้อได้ทันที / ขายที่ราคาขายได้ทันที
  = กำไร/ขาดทุนรวมส่วนต่างแล้ว (ใกล้ของจริงกว่า; ยังไม่รวมค่า Gold)
- ถามจาก trade API ทางการของ GGG 2 คำขอต่อครั้ง เฉพาะตอนกดเอง (cache 2 นาที, เคารพ rate limit).
  ถ้า GGG ตอบ **403** (หน้า trade ติดการยืนยันตัวตนของเว็บ) ใช้ปุ่ม **"เปิดหน้า Exchange ในเบราว์เซอร์"** แทน

ใช้ใน terminal ก็ได้:

```bash
py -m poe_price.market                              # สรุปตลาด
py -m poe_price.market --mode volume --min-volume 100 --unit exalted
py -m poe_price.market buy "Orb of Chance" 50       # ซื้อสมมติ
py -m poe_price.market trades                       # ดูกำไร/ขาดทุน
py -m poe_price.market sell 1                       # ขายสมมติรายการ #1
py -m poe_price.market book "Orb of Chance"         # ราคาซื้อ/ขายได้ทันทีใน Exchange ของ GGG
py -m poe_price.market buy "Orb of Chance" 50 --real   # ซื้อสมมติที่ราคาจริงใน Exchange
```

---

# สำหรับนักพัฒนา

## โครงสร้าง

```
poe_price/
  models.py      โครงข้อมูล PriceEntry / PriceSnapshot
  normalizer.py  ปรับชื่อให้เป็นมาตรฐาน (API กับ OCR match กันได้)
  client.py      ยิง poe.ninja PoE2 exchange API + parse JSON
  matcher.py     fuzzy matching: gem -> exact -> prefix -> fuzzy (Levenshtein)
  repository.py  cache + auto-refresh ตามรอบ cache ของ poe.ninja (ETag/304) + ค้นราคา (get / match)
  history.py     ประวัติราคาในเครื่อง (jsonl ต่อลีก, 30 วัน)
  market.py      สรุปตลาด (ขึ้น/ลง/วอลุ่ม/เทียบเฉลี่ย) + CLI เทรดสมมติ
  paper.py       เทรดสมมติ (จดราคาซื้อ/ขาย คิดกำไรเทียบถือ divine/exalted)
  exchange.py    ราคาซื้อ/ขายได้ทันทีจาก Currency Exchange ของ GGG (order book, เปิดเอง)
  market_window.py  หน้าต่าง "ตลาด & เทรดสมมติ" (ttk)
  capture.py     จับภาพหน้าจอด้วย ctypes ล้วน
  ocr/           อ่านข้อความจากภาพ (pluggable engine: base.py + windows_ocr.py)
  scan.py        รวม capture + OCR + match
  tooltip.py     หา tooltip ของไอเทมในผล OCR แล้วข้ามบรรทัดใน/ใต้ tooltip
  autoscan.py    สแกนอัตโนมัติ: ลายเซ็นจอแบบถูก ๆ + ตัดสินใจว่าเมื่อไหร่ควร OCR ใหม่ (ตรรกะล้วน)
  stash_search.py  สร้างข้อความค้นหา stash ของ waystone (regex ช่วงตัวเลข, ตรรกะล้วน)
  search_window.py  หน้าต่าง "ค้นหา stash" (ttk)
  config.py      เก็บค่าตั้งค่า (JSON ที่ %LOCALAPPDATA%\PoePriceHelper)
  overlay.py     หน้าต่างโปร่งแสง คลิกทะลุ วาดราคา (tkinter + ctypes)
  hotkeys.py     global hotkey (RegisterHotKey, ctypes)
  settings.py    หน้าต่างตั้งค่า (ttk)
  theme.py       ธีมมืดโทนทองของหน้าต่างตั้งค่า / วิธีใช้ / ตลาด (ttk "clam")
  app.py         ตัวโปรแกรมหลัก (overlay + hotkey + worker)
  __main__.py    CLI เช็คราคา
run.py           entry point (สำหรับ build .exe)
tests/           เทสต์ offline (ไม่ยิงเน็ต/ไม่แตะหน้าจอ)
```

## ใช้เป็น library

```python
from poe_price import PriceRepository

repo = PriceRepository(league="Conquerors of Wraeclast")
repo.fetch()
entry = repo.get("Divine Orb")          # exact -> PriceEntry | None
result = repo.match("divlne orb")       # fuzzy: ทนชื่อเพี้ยน (สำหรับ OCR)
if result.matched():
    print(result.key, result.entry.divine_value, result.entry.chaos_value)
```

## รันเทสต์

```bash
py -m unittest discover -s tests -v
```

## API & การจับคู่ราคา

`GET https://poe.ninja/poe2/api/economy/exchange/current/overview?league=<ลีก>&type=<หมวด>`

ดึง 14 หมวด (type ภายในบางตัวไม่ตรง slug): `Currency`, `Fragments`, `UncutGems`,
`LineageSupportGems`, `Essences`, `SoulCores`, `Idols`, `Runes`, `Expedition`,
`Verisium`, `Ritual`, `Abyss`, `Breach`, `Delirium`. ราคาแปลงเป็น divine /
exalted / chaos ผ่าน `core.rates`.

ของแบบชิ้นใช้ `GET https://poe.ninja/poe2/api/economy/stash/current/item/overview?league=<ลีก>&type=<หมวด>`
(`UniqueWeapons`, `UniqueArmours`, `UniqueAccessories`, `UniqueJewels`, `UniqueFlasks`,
`UniqueCharms`, `UniqueTablets`, `PrecursorTablets`) — `core.rates` แบบเดียวกัน.

การจับคู่ชื่อ: gem (ปักหมุดชนิด+เลเวล) → exact (currency) → unique (ชื่อ / ชื่อ+base,
เลือก variant) → precursor tablet (base ล้วน = ช่วงราคา, magic = ราคา Magic) →
prefix (≥10 ตัว) → fuzzy Levenshtein (>0.84; unique ต้อง ≥8 ตัวและ >0.88) +
แก้ OCR อ่านเลขเพี้ยน (1↔l/I) ใน parse_quantity

---

# เครดิต & ข้อมูลราคา (Credits)

ข้อมูลราคาทั้งหมดมาจาก **[poe.ninja](https://poe.ninja/poe2)** — ขอบคุณที่ทำข้อมูลเศรษฐกิจ
PoE2 ให้ชุมชนใช้ฟรี 🙏 โปรแกรมนี้ดึงข้อมูลแบบ **เบามือ** (cache + รีเฟรชตามรอบ cache ของ poe.ninja ส่ง ETag ข้อมูลไม่เปลี่ยน = 304,
อ่านอย่างเดียว ไม่ redistribute) โปรแกรมนี้ไม่ได้สังกัด poe.ninja หรือ Grinding Gear Games

# สนับสนุน (Support)

โปรแกรมนี้ฟรีและโอเพนซอร์สเต็มตัว ไม่มีล็อกฟีเจอร์ ไม่มีโฆษณา
ถ้าอยากสนับสนุนให้พัฒนาต่อ → **สมัครสมาชิกช่อง [Nokranger (YouTube)](https://www.youtube.com/c/NokrangerChannel/join)** 🙏
(หรือกดได้จากในแอป: หน้า Settings → ปุ่ม F8)

# License

[MIT License](LICENSE) © Nokranger

โอเพนซอร์ส ใช้/แก้/แจกต่อได้อย่างอิสระ
