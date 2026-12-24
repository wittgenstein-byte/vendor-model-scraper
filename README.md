# Vendor Model Scraper

ระบบตรวจสเปกโมเดลและราคา **Google Gemini API และ OpenAI** จากเอกสารสาธารณะ เก็บประวัติราคาด้วย SQLite บนเครื่องและแสดงหลักฐานจากเอกสารต้นฉบับผ่าน Dashboard ภาษาไทย

## ติดตั้งและเปิดใช้งาน

ใช้ PowerShell 7 และ `uv` จากโฟลเดอร์โปรเจกต์ สคริปต์จะติดตั้ง Python 3.12 และ dependency ตาม `uv.lock` ในสภาพแวดล้อมของโปรเจกต์หากยังไม่มี

```powershell
./scripts/Install.ps1
./scripts/Start-Dashboard.ps1
```

เปิด [Dashboard](http://127.0.0.1:8765/vms/) ได้จากเครื่องเดียวกัน ปิดด้วย Ctrl+C ในหน้าต่างที่ใช้รัน ปุ่ม **ดึงข้อมูลทั้งหมด** และรอบรายวันอ่านทุก vendor ที่เปิดใช้งานใน `vendors/*.yaml` หากเปลี่ยน config ให้เปิด Dashboard ใหม่ ถ้าเปิดหลังเวลาที่กำหนด ระบบจะตรวจว่าต้องรันชดเชยหรือไม่ทันที การสั่งเองไม่ตัดสิทธิ์รอบอัตโนมัติ

- **ภาพรวม** แสดงเวลาสำเร็จล่าสุดและรุ่นที่ควรตรวจสอบ เมื่อแหล่งหลักล้มเหลวระบบยังคงแสดงข้อมูลรอบสำเร็จล่าสุด
- **ตารางโมเดล** ค้นหา กรอง เรียง เลือกคอลัมน์ และกดแถวเพื่อดูรายละเอียด ราคาหลักใช้ Standard Paid ต่อ 1 ล้าน token ดูราคาทุกหน่วยและทุกเงื่อนไขในหน้ารายละเอียด
- **ตรวจหลักฐาน** ชี้หรือโฟกัสค่าที่ขีดเส้นใต้เพื่อดูข้อความและเวลาที่ดึง กดค่าเพื่อเปิดเว็บทางการ หรือกด ▤ เพื่อเปิดสำเนาตาม SHA-256 ที่บันทึกไว้
- **ประวัติราคา** แยกการเปลี่ยนแปลงที่ตรวจพบจากราคาที่ประกาศล่วงหน้า กราฟรายโมเดลแสดงราคาแยกตามส่วนประกอบ tier และเงื่อนไข
- **การเปลี่ยนแปลง** เปรียบเทียบกับรอบที่สำเร็จก่อนหน้า ตรวจ HTTP status และข้อผิดพลาดได้ใน **สถานะการทำงาน**
- ทุกตารางส่งออก CSV ตามการกรอง การเรียง และคอลัมน์ที่เลือกครบทุกหน้า ไฟล์ใช้ UTF-8 BOM และหัวคอลัมน์ภาษาอังกฤษ

### คำสั่งอื่น

```powershell
# รันครั้งเดียวโดยไม่เปิดเว็บ
./.venv/Scripts/python.exe -m core run --vendor google
./.venv/Scripts/python.exe -m core run --vendor openai

# ทดลองด้วยไฟล์ Phase 0 โดยไม่ต่อเครือข่าย ใช้ฐานแยกใน data/demo
./scripts/Start-Dashboard.ps1 -Demo -Port 8766

# เปลี่ยนเวลา พอร์ต และโฟลเดอร์เก็บข้อมูล
./scripts/Start-Dashboard.ps1 -Time '07:30' -Port 8767 -DataDirectory './data'
```

ชุดทดลองมีหน้ารายละเอียดและ model card เฉพาะ Carbon จึงมีสถานะแหล่งข้อมูลไม่พร้อมสำหรับรุ่นอื่น สามารถทดสอบ Dashboard ได้โดยไม่ปะปนกับประวัติราคาจริง

### ตั้งรอบรายวัน

ระหว่างที่โปรแกรมเปิดอยู่ ระบบตรวจทุกนาทีและดึงวันละครั้ง ค่าเริ่มต้น 06:00 น. เวลาไทย หากปิดข้ามหลายวันจะชดเชยหนึ่งครั้ง ใช้ไฟล์ล็อกป้องกันงานซ้อนและฐานข้อมูลบันทึกวันที่รันแล้ว

เมื่อต้องการให้ Windows เรียกงานแม้ไม่ได้เปิด Dashboard ให้ลงทะเบียนด้วยบัญชีผู้ใช้ปัจจุบัน สคริปต์สร้างงานตามเวลาและเมื่อเข้าสู่ระบบ ตั้งเวลาและโฟลเดอร์ให้ตรงกับ Dashboard ใช้ `-WhatIf` เพื่อดูก่อนลงทะเบียน

```powershell
./scripts/Register-DailyRun.ps1 -Time '06:00' -DataDirectory './data'
```

งานใช้ชื่อ `VendorModelScraper-<ชื่อผู้ใช้>` จัดการหรือยกเลิกได้ใน Windows Task Scheduler การติดตั้งปกติไม่สร้างงานนี้

### สำรองและย้ายเครื่อง

รอให้การดึงข้อมูลจบ ปิดโปรแกรมและหยุดงานตามเวลาชั่วคราว จากนั้นคัดลอกโฟลเดอร์ข้อมูลทั้งชุด รวม `catalog.sqlite`, `raw/`, `runs.jsonl` และไฟล์ระบุโหมด ติดตั้งโปรเจกต์บนเครื่องใหม่แล้วชี้ `-DataDirectory` ไปยังสำเนา ตรวจรอบล่าสุดและทดลองเปิดต้นฉบับจากประวัติราคา

ค่าปกติเก็บ snapshot 365 วันและไฟล์ gzip 90 วัน ปรับด้วย `VMS_SNAPSHOT_DAYS` และ `VMS_RAW_DAYS` ระบบเก็บ snapshot สำเร็จล่าสุด ประวัติราคาและต้นฉบับที่อ้างโดยเหตุการณ์ราคาไว้ต่อไป ไฟล์ที่มีข้อความตรงรูปแบบกุญแจจะถูกปิดบังก่อนบันทึกและคำนวณ hash ตรวจได้จาก `redacted` ในผลรายแหล่ง

### ทดสอบและพัฒนาต่อ

```powershell
./scripts/Install.ps1 -Development
./.venv/Scripts/python.exe -m pytest -q
./.venv/Scripts/ruff.exe check adapters core web tests
```

ชุดทดสอบใช้ไฟล์ใน `tests/fixtures/google/` และ HTTP จำลอง การทดสอบเบราว์เซอร์ใช้ Chrome ที่ติดตั้งไว้ หรือกำหนด `$env:VMS_BROWSER = 'msedge'` เพื่อใช้ Edge ใช้ `-m "not browser"` เมื่อต้องการรันเฉพาะชุดที่ไม่เปิดเบราว์เซอร์

ระบบอ่าน `vendors/<slug>.yaml` และโหลด `adapters/<slug>.py` อัตโนมัติ โดย adapter รับ `parse(source_id, raw_document)` แล้วคืนรายการข้อมูล หลักฐาน และลิงก์สำหรับจัดคิว วางไฟล์ทดสอบกับ manifest ใน `tests/fixtures/<slug>/` ส่วนกลางรับผิดชอบการเข้าถึงเครือข่าย ตรวจสอบ และเขียนฐานข้อมูลทั้งหมด

## ขอบเขตการเข้าถึง

ไม่ต้องใช้ API key ไม่เรียก vendor API หรือ Vertex AI ตรวจ robots ก่อนดึงเอกสารและจำกัดคำขอต่อโดเมนตาม SRS ถ้าเปลี่ยนไป URL นอกขอบเขต พบหน้า block หรือ CAPTCHA จะหยุดแหล่งนั้น ข้อมูลที่ยังตรวจยืนยันไม่ได้จะแสดงสถานะกำกับ โดยเฉพาะรุ่นที่ระบุ input แยกแต่ไม่มี context รวมที่ยืนยันได้

## ตรวจ Knowledge cutoff รอบ 02

เปิดรายละเอียดรุ่นเพื่อดูวันที่ตามความละเอียดที่ Google ประกาศ เลื่อนเมาส์ไปที่สถานะเพื่อดูเหตุผล และเปิดลิงก์หรือสำเนาเพื่อตรวจหลักฐาน หากพบ `source_unavailable` ให้ดูหน้าแสดงผลการทำงาน ค้นด้วยรหัสรอบหรือ ID รุ่น แล้วตรวจ HTTP และปลายทาง redirect ก่อนลองใหม่

- `not_published` หมายถึงตรวจแหล่งที่เกี่ยวข้องแล้วไม่พบประกาศสำหรับ ID นั้น ระบบตรวจใหม่ทุกครั้งและไม่ใช้วันของรุ่นฐานแทน
- `parse_failed` หมายถึงยังอ่านหรือยืนยันข้อมูลไม่ได้ ส่วน `conflict` ให้เทียบหลักฐานแต่ละฝั่ง และ `not_applicable` ใช้กับภาพและวิดีโอ
- CSV รายละเอียดคงคอลัมน์ `knowledge_cutoff` และแยกสถานะ ความละเอียด ชนิด และเหตุผล ข้อจำกัด input/output แสดงแยกจาก context รวม

รันทดสอบย้อนหลังโดยไม่ติดต่อ Google ด้วย `.venv/Scripts/python.exe -m pytest -q tests/test_cutoff.py tests/test_round02.py` จากโฟลเดอร์โปรเจกต์ ชุดทดสอบใช้เอกสารบีบอัดและ manifest ใน `tests/fixtures/google/round02/` และเขียนฐานข้อมูลชั่วคราวแยกจากข้อมูลใช้งาน

## สร้างชุดตรวจรับราย vendor จาก Run ID

ค่าเริ่มต้นคือ Google ใช้ `--vendor openai` กับคำสั่ง build สำหรับ OpenAI แยกโฟลเดอร์ตาม vendor แม้ดึงใน Run ID เดียวกัน คำสั่ง capture และ summarize อ่านข้อมูลจากชุดที่เลือก

```powershell
$runId = (Get-Content data/runs.jsonl | ConvertFrom-Json | Where-Object { $_.vendor -eq 'openai' -and $_.status -eq 'success' } | Select-Object -Last 1).run_id
$out = "docs/implementation-05-evidence/$runId/openai"
./.venv/Scripts/python.exe -m scripts.acceptance build $runId --vendor openai --seed 5005 --out $out
./.venv/Scripts/python.exe -m scripts.acceptance capture --out $out
./.venv/Scripts/python.exe -m scripts.acceptance summarize --out $out
```

OpenAI ใช้ `developers.openai.com/api/docs/` เฉพาะแหล่งใน `vendors/openai.yaml` ดูราคาตาม tier, prompt_tokens และ cache_ttl ในรายละเอียด ค่าบริการเครื่องมือผูกกับรายการ Supported tools ของแต่ละรุ่น หน่วย container คือหนึ่ง session 20 นาทีต่อขนาดที่ระบุ กรณี alias ไม่มีราคาตรง ID ให้ตรวจคำเตือน V-13 ก่อนเทียบราคา

ระบุ Run ID ที่สำเร็จ, seed และโฟลเดอร์ปลายทางว่าง ค่าเริ่มต้นของ `--data` คือ `data/` ของโครงการ หรือระบุโฟลเดอร์สำรองที่มีฐาน SQLite และ raw ของรอบนั้น

```powershell
$runId = 'c93d0b52d70a45fa98e50fd6bc2183bd'
$out = "docs/implementation-05-evidence/$runId"
./.venv/Scripts/python.exe -m scripts.acceptance build $runId --seed 5005 --out $out --data path/to/data
./.venv/Scripts/python.exe -m scripts.acceptance capture --out $out --data path/to/data
./.venv/Scripts/python.exe -m scripts.acceptance summarize --out $out
```

- `build` อ่าน SQLite แบบ read-only ตรง Run ID และบันทึก seed, ประชากร, hash, เวลาของรอบ และผลตรวจหลักฐานลงชุดตรวจรับ ระบุ `--scrape-commit` เมื่อยืนยัน commit ของงานดึงได้ หากฐานลบ snapshot ไปแล้ว คำสั่งจะแจ้ง Run ID ที่ขาด ถ้าไฟล์ raw หายหรือเสีย ผลระบุถึง Model ID และฟิลด์
- `capture` สร้างภาพ Chrome จาก snapshot ที่ hash ตรง manifest และแสดงผลผ่าน Dashboard ในโหมดทดสอบ ใช้ข้อมูลจากรอบที่เลือกแม้จะมีรอบใหม่กว่า
- ผู้ตรวจกรอกเฉพาะ `reviewer`, `reviewed_at` (ISO 8601 พร้อม offset เช่น `2026-12-18T18:00:00+07:00`), `result` (`pass` หรือ `different`) และ `reason` เมื่อพบความต่าง ใน `catalog.csv`, `sample3.csv` และ `sample20.csv` หากแก้ใน Excel ให้นำเข้าคอลัมน์เป็นข้อความเพื่อรักษา ID เวลา และเลขทศนิยม แล้วบันทึก CSV UTF-8
- `summarize` ใช้ `manifest.json` และ `review-original.json` ตรวจแถวเดิม จับค่าต้นฉบับที่ถูกแก้ แถวซ้ำหรือขาด และผลคนละรอบ ดูรายการที่ต้องดำเนินการต่อจาก `pending.csv` ส่วน `targeted.csv` สำหรับ Flash Preview และ customtools แยกจากผลสรุป AC-02
- การรันซ้ำในปลายทางเดิมคืน manifest เดิมและรักษาแบบตรวจที่กรอกแล้ว เมื่อข้อมูลหรือ seed เปลี่ยนให้ใช้โฟลเดอร์ใหม่ เก็บชุดตรวจรับทั้งหมดในเครื่องตาม `AGENTS.md`

### ทดสอบ Anthropic Claude API แบบออฟไลน์

Config ของ Anthropic ปิดไว้สำหรับการรันประจำ ระหว่างรอยืนยันสิทธิ์ใช้งานเอกสารตาม SRS §11 ใช้ fixture จำลองใน `tests/fixtures/anthropic/` ทดสอบร่วมกับ Replay ของ Google และ OpenAI

```powershell
./.venv/Scripts/python.exe -m pytest -q tests/test_anthropic.py tests/test_openai.py tests/test_recovery.py
```

หากมีฐาน replay ที่มี snapshot ของ Anthropic ให้ใช้ `scripts.acceptance build <run-id> --vendor anthropic --data <fixture-data> --seed 6006 --out <folder>` ตามด้วย `capture` และ `summarize` ตาราง `completeness.csv` นับรุ่นข้อความที่ยืนยันค่าได้ต่อฟิลด์ และ `field-gaps.csv` แสดง Model ID กับสถานะของค่าที่ขาด ผลตรวจหลักฐานรายรายการอยู่ใน `evidence-counts.csv`

## สคริปต์ทดลองเดิมสำหรับ Phase 0

สคริปต์ส่วนนี้อ้างอิงหลาย vendor ใน SRS และแยกจากโปรแกรมรอบแรก การใช้งาน Google ตามปกติไม่ต้องรันสคริปต์นี้

ใช้ PowerShell 7 และ curl.exe บน Windows จากโฟลเดอร์โปรเจกต์

```powershell
./scripts/Invoke-Phase0.ps1 -ListOnly
./scripts/Invoke-Phase0.ps1
./scripts/Invoke-Phase0.ps1 -OnlyHost aistudio.google.com
```

`-ListOnly` แสดง URL ที่อ่านจาก SRS โดยไม่ต่อเครือข่าย สคริปต์ตรวจ robots.txt ก่อนขอหน้าเอกสารและส่งคำขอทีละรายการ โดยเว้นอย่างน้อย 1.05 วินาทีต่อคำขอ หน้าเอกสารของ Alibaba Cloud และ BytePlus ยังพักตามผล Phase 0 รวมถึงเมื่อเลือกด้วย `-OnlyHost`

ผลแต่ละรอบอยู่ที่ `phase0-output/<run-id>/` มี `robots.json`, log ราย URL แบบ JSON Lines และ response body สำหรับตรวจสอบ SHA-256 โฟลเดอร์ผลลัพธ์ถูก ignore ใน Git การเทียบ 7 ฟิลด์และการอ่านเงื่อนไขของ vendor เป็นส่วนของการตรวจรายงานด้วยมือ
