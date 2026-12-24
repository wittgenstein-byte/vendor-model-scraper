# ติดตั้ง Vendor Model Scraper

ใช้ Linux x86-64 ที่มี Docker Engine และ Docker Compose v2 ขึ้นไปซึ่งรองรับ `up --wait` และ `run --pull never` ชุดนี้รันบริการเดียวบนเครื่องเฉพาะของผู้ดูแลผ่าน `network_mode: host` และแอปฟังเฉพาะ `127.0.0.1` ให้ตรวจว่านโยบายเครื่องอนุญาตให้แชร์ network namespace หากใช้ Docker Desktop ต้องเปิด host networking ก่อน [คู่มือ Docker](https://docs.docker.com/engine/network/drivers/host/)

การเปิดผ่าน LAN/อินเทอร์เน็ตหรือใช้ร่วมกันหลายคนต้องทำระบบล็อกอิน บทบาท audit log และข้อจำกัดเครือข่ายก่อน ใช้ named volume บนดิสก์ในเครื่องที่รองรับ SQLite locking และหยุดตัวรันเดิมก่อนย้ายข้อมูล

## ติดตั้ง

ในโฟลเดอร์ release ตรวจรายการไฟล์ SHA-256 และสถาปัตยกรรมใน `RELEASE.json` หาก `candidate` เป็น `true` ให้ใช้กับเครื่องทดสอบ เก็บ credentials สำหรับ registry แยกจาก `.env`

```sh
sha256sum -c SHA256SUMS
cp .env.example .env
docker compose config --quiet
```

ตรวจว่าพอร์ตว่างและ `VMS_VOLUME` ชี้ volume ที่ตั้งใจใช้ เลือกวิธีนำเข้า image ตามที่ได้รับ

- **ไฟล์ tar** คง `VMS_IMAGE` ตามตัวอย่างของ release แล้วรัน `docker image load -i vendor-model-scraper-<version>-linux-amd64.tar` ด้วยชื่อจริงตาม manifest
- **Registry ภายในทีม** กำหนด `VMS_IMAGE=registry/repository@sha256:…` จากผู้ดูแล registry ใน `.env` แล้วรัน `docker compose pull` ตรวจ digest/architecture ของ image ที่ได้ วิธีนี้ต้องมี registry ที่ทีมเข้าถึงได้

```sh
docker compose up -d --no-build --pull never --wait
docker compose ps
docker compose logs --tail 100 dashboard
curl --fail http://127.0.0.1:8765/vms/healthz
```

เปิด `http://127.0.0.1:8765/vms/` และ `/vms/catalog` ตามพอร์ตที่เลือก volume ใหม่จะมีแค็ตตาล็อกว่าง เมื่อทีมตรวจสิทธิ์ในการเข้าถึงเอกสารของ vendor ที่เปิดใช้และการเชื่อมต่ออินเทอร์เน็ตแล้ว จึงเริ่มงาน manual หรือกำหนด `VMS_SCHEDULE=true` และรัน `up` อีกครั้ง ค่าเริ่มต้นของ Compose คือปิด scheduler เมื่อเปิด ค่าเวลาเริ่มต้นคือ 06:00 เวลาไทยและอาจชดเชยทันทีหลังเริ่ม ตรวจ Run ID และผลราย vendor ใน D-06

## สำหรับ Nginx

- ตั้ง `VMS_PUBLIC_ORIGIN` เป็น HTTPS origin ที่ผู้ใช้เปิดจริง เช่น `https://cons.askme.co.th` ใช้ชื่อโฮสต์ตัวพิมพ์เล็กและระบุพอร์ตเฉพาะเมื่อใช้พอร์ตอื่นนอกจาก 443 เว้นค่าว่างสำหรับการใช้เฉพาะในเครื่อง
- ให้ Nginx เชื่อมต่อ upstream ที่ `http://127.0.0.1:8765` ตามพอร์ตที่กำหนด แอปฟังเฉพาะ loopback จึงต้องให้ Nginx เข้าถึง loopback เดียวกัน ส่ง `/vms/` และเส้นทางย่อยพร้อม query string ตามเดิม โดยใช้ `proxy_pass` แบบไม่มี URI สำหรับ `/vms` ให้ Nginx ส่งต่อให้แอปหรือ redirect ไป `/vms/` พร้อมเก็บ query string [คู่มือ Nginx](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_pass)
- ส่ง `Host` ตาม authority ของ URL สาธารณะ เช่น `proxy_set_header Host $http_host` และส่ง `Origin` กับ `X-Local-Run` จากเบราว์เซอร์ตามเดิม `POST /vms/run` ตรวจ `Host` และ `Origin` กับ `VMS_PUBLIC_ORIGIN` โดยแอปใช้ค่าที่กำหนดนี้โดยตรง ตรวจว่าการควบคุมสิทธิ์ของ Nginx ครอบคลุมทุกเส้นทางใต้ `/vms/`
- ตรวจผ่าน Nginx ว่าเปิดหน้า `/vms/` โหลด `/vms/assets/` อ่าน `/vms/catalog` และเริ่ม scrape ได้หลังผ่านการควบคุมสิทธิ์ สำหรับชุด `deploy/github` ที่ยังตรึง revision เดิม ให้ใช้ `VMS_HEALTH_PATH=/healthz` จนกว่าจะอัปเดต Dockerfile ให้ชี้ revision ที่รองรับ `/vms` แล้วเปลี่ยนเป็น `/vms/healthz`

## สำรองและกู้คืน

หยุดตัวรันบนโฮสต์และทุก container ที่ใช้ volume ก่อนสำรอง พื้นที่บน volume ต้องพอสำหรับสำเนาฐาน SQLite ชั่วคราว การสำรองรวมข้อมูลจาก SQLite WAL ด้วย SQLite Backup API ควบคู่กับ `runs.jsonl` และ `mode` เก็บไฟล์สำรองกับ `.env` ไว้ในที่ที่จำกัดสิทธิ์

```sh
docker compose stop dashboard
sh catalog.sh backup /secure/vms-2026-12-21.backup.tar
```

ชุดสำรองมี `BACKUP.json` พร้อมเวลาไทย ตัวอ้างอิง image, image ID, SHA-256 และผลตรวจ SQLite การกู้คืนตรวจ checksum, schema, integrity, จำนวน snapshots, price events, auto runs และ Run ID ก่อนย้ายข้อมูลลง volume เปล่า ผู้ดูแลตรวจลิงก์หลักฐานใน Dashboard หลังเปิดระบบ

```sh
export VMS_VOLUME=vms-catalog-restore
export VMS_PORT=18765
export VMS_SCHEDULE=false
sh catalog.sh restore /secure/vms-2026-12-21.backup.tar
docker compose up -d --no-build --pull never --wait
```

เมื่อย้ายจาก Windows ให้หยุด dashboard และ scheduled task ก่อน ใช้ SQLite Backup API สร้างสำเนา `catalog.sqlite` ที่รวม WAL แล้วนำสำเนากับ `runs.jsonl` และ `mode` ที่เกี่ยวข้องเข้า volume ใหม่ให้ UID/GID 10001 เป็นเจ้าของ การย้ายแบบนี้ต้องตรวจ `PRAGMA integrity_check` และเทียบรายการข้างต้นก่อนสลับมาใช้จริง ไฟล์ `raw/` รุ่นเก่าอยู่นอกชุดสำรองและชุดติดตั้ง ให้พิจารณาลบจากเครื่องเดิมแยกหลังตรวจผลกู้คืนและตามนโยบายของทีม ประวัติหลักฐานเปิดหน้าเว็บทางการปัจจุบัน ซึ่งอาจเปลี่ยนจากวันที่ดึง

## อัปเกรดหรือย้อนรุ่น

1. หยุดตัวรันและสำรอง เก็บ release เดิมและ image ตาม tag/digest ที่เจาะจง ตรวจ schema ที่รองรับใน manifest ทั้งสองรุ่น
2. เปิด release ใหม่กับ volume กู้คืนสำหรับตรวจสอบ ปิด scheduler และใช้พอร์ตแยก ตรวจ health, logs, Run ID และลิงก์จาก Dashboard ก่อนสลับ
3. หากอัปเกรดไม่ผ่าน ให้หยุดรุ่นใหม่ เปิด release เดิมด้วยสำเนาก่อนอัปเกรดใน volume แยก หากย้อนรุ่นเก่าที่ต้องใช้ไฟล์ raw ให้ตรวจความพร้อมของสำเนาเก่าที่ดูแลอยู่ก่อน
4. เปิด scheduler อีกครั้งหลังยืนยันผล คำสั่ง `docker compose stop` จะรอการปิดงานตาม grace period หลีกเลี่ยง `docker compose down -v` กับ volume ใช้งาน
