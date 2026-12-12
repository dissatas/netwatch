# NetWatch — Internet Down Alert

ตรวจสอบการเชื่อมต่ออินเทอร์เน็ตอย่างต่อเนื่อง และแจ้งเตือนทันทีเมื่อใช้งานไม่ได้ (Windows)

- Ping หลายปลายทาง + Latency / Packet Loss · HTTP/HTTPS · DNS Resolution · Gateway / WAN
- แจ้งเตือนเมื่อผิดปกติ 3 ครั้งติดกัน + Recovery Alert พร้อม Downtime
- วิเคราะห์สาเหตุ 5 ขั้น (WAN → Gateway → ISP → DNS/Web → ปกติ)
- Telegram · Email · LINE (Messaging API) · Microsoft Teams · Slack · Webhook/SMS
- Dashboard บนเว็บ http://127.0.0.1:8080/

## ดาวน์โหลดและติดตั้ง (ไม่ต้องมี Python)

ไปที่ **Releases** → ดาวน์โหลด `NetWatch-Setup.exe` → รัน → ไปที่แท็บ "ตั้งค่า" ใน Dashboard

ไฟล์ exe สร้างอัตโนมัติด้วย GitHub Actions (`.github/workflows/build.yml`)
ออกเวอร์ชันใหม่: แก้ `APP_VERSION` ใน `app/netwatch.py` (เช่น `1.0.1`) แล้ว commit/push เข้า `main` ระบบจะ build และสร้าง Release `v1.0.1` ให้เอง (หรือสร้าง tag `v*` ก็ได้)

รายละเอียดการตั้งค่าทั้งหมดอยู่ใน [README_TH.md](README_TH.md)
