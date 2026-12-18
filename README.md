# Vendor Model Scraper

ต้นแบบสำหรับทดลองเข้าถึงเอกสารสาธารณะตาม [SRS หัวข้อ 11](docs/SRS-vendor-model-scraper.md)

## รัน Phase 0

ใช้ PowerShell 7 และ curl.exe บน Windows จากโฟลเดอร์โปรเจกต์

```powershell
./scripts/Invoke-Phase0.ps1 -ListOnly
./scripts/Invoke-Phase0.ps1
./scripts/Invoke-Phase0.ps1 -OnlyHost aistudio.google.com
```

`-ListOnly` แสดง URL ที่อ่านจาก SRS โดยไม่ต่อเครือข่าย สคริปต์ตรวจ robots.txt ก่อนขอหน้าเอกสารและส่งคำขอทีละรายการ โดยเว้นอย่างน้อย 1.05 วินาทีต่อคำขอ หน้าเอกสารของ Alibaba Cloud และ BytePlus ยังพักตามผล Phase 0 รวมถึงเมื่อเลือกด้วย `-OnlyHost`

ผลแต่ละรอบอยู่ที่ `phase0-output/<run-id>/` มี `robots.json`, log ราย URL แบบ JSON Lines และ response body สำหรับตรวจสอบ SHA-256 โฟลเดอร์ผลลัพธ์ถูก ignore ใน Git การเทียบ 7 ฟิลด์และการอ่านเงื่อนไขของ vendor เป็นส่วนของการตรวจรายงานด้วยมือ
