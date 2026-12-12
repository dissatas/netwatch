# NetWatch — Internet Down Alert

โปรแกรมตรวจสอบการเชื่อมต่ออินเทอร์เน็ตอย่างต่อเนื่อง และแจ้งเตือนทันทีเมื่อใช้งานไม่ได้
ทำงานเบื้องหลังตั้งแต่เปิดเครื่อง (ไม่ต้อง Login) พร้อมหน้า Dashboard บนเว็บ

## สิ่งที่ตรวจสอบ (ทุก 30 วินาที — ปรับได้)

| รายการ | ค่าเริ่มต้น |
|---|---|
| Ping หลายปลายทาง + Latency / Packet Loss | 8.8.8.8, 1.1.1.1, 9.9.9.9 |
| Website HTTP/HTTPS | https://www.google.com, https://www.cloudflare.com |
| DNS Resolution | google.com, microsoft.com ผ่าน DNS ของเครื่อง + 8.8.8.8 + 1.1.1.1 |
| Gateway / WAN Interface | ตรวจหา Default Gateway อัตโนมัติ |

- **แจ้งเตือน** เมื่อผิดปกติติดกัน 3 ครั้ง (ประมาณ 1.5 นาที) และส่ง **Recovery Alert** พร้อมระยะเวลา Downtime เมื่อกลับมาใช้งานได้
- **วิเคราะห์สาเหตุอัตโนมัติ** 5 ขั้น: WAN Interface Down → Gateway ไม่ตอบสนอง → ปัญหา ISP/เส้นทางภายนอก → DNS/Web ใช้งานไม่ได้ → ปกติ
- **ช่องทางแจ้งเตือน:** Telegram, Email (SMTP), LINE (Messaging API), Microsoft Teams, Slack และ Webhook (ต่อกับ SMS Gateway, n8n หรือระบบ ITSM ได้)

## วิธีติดตั้ง (แบบที่ 1 — ใช้ Python)

1. ติดตั้ง Python 3.8 ขึ้นไปจาก https://www.python.org/downloads/windows/
   ติ๊ก **"Install for all users"** และ **"Add python.exe to PATH"** (ห้ามใช้ Python จาก Microsoft Store)
2. แตกไฟล์ zip แล้ว **ดับเบิลคลิก `install.bat`** (ระบบจะขอสิทธิ์ Administrator)
3. ตัวติดตั้งจะทำสิ่งต่อไปนี้ให้
   - คัดลอกโปรแกรมไปที่ `C:\NetWatch`
   - สร้าง Scheduled Task ชื่อ `NetWatch` ที่รันด้วยบัญชี SYSTEM ตอนเปิดเครื่อง และรีสตาร์ทเองถ้าโปรแกรมหยุดทำงาน
   - สร้าง Shortcut **"NetWatch Dashboard"** บน Desktop
   - เปิด Dashboard ที่ http://127.0.0.1:8080/
4. ไปที่แท็บ **ตั้งค่า** → เปิดช่องทางแจ้งเตือน → กด **ทดสอบ** → กด **บันทึกการตั้งค่า**

ไม่ต้อง `pip install` อะไรเพิ่ม เพราะโปรแกรมใช้แค่ Python standard library

## วิธีติดตั้ง (แบบที่ 2 — ทำเป็น Setup.exe ไม่ต้องลง Python ที่เครื่องปลายทาง)

1. ที่เครื่องที่มี Python ให้รัน `build_exe.bat` ซึ่งจะสร้าง `dist\NetWatch.exe`
2. ติดตั้ง Inno Setup 6 (https://jrsoftware.org/isdl.php) แล้วรัน `build_exe.bat` อีกครั้ง
   จะได้ไฟล์ `Output\NetWatch-Setup.exe`
3. นำ `NetWatch-Setup.exe` ไปติดตั้งที่เครื่องอื่น ๆ ได้เลย (ถอนการติดตั้งได้จาก Apps & Features)

> ไฟล์ exe ที่สร้างด้วย PyInstaller บางครั้งโดน Antivirus/EDR ตรวจจับผิดพลาด (false positive) ถ้าเป็นเช่นนั้นให้เพิ่ม `C:\NetWatch\NetWatch.exe` เป็น exclusion

## การตั้งค่าช่องทางแจ้งเตือน

| ช่องทาง | สิ่งที่ต้องใช้ |
|---|---|
| **Telegram** | สร้างบอทกับ @BotFather เพื่อรับ Token แล้วเพิ่มบอทเข้ากลุ่มและพิมพ์ข้อความ 1 ครั้ง จากนั้นเปิด `https://api.telegram.org/bot<TOKEN>/getUpdates` เพื่อดู `chat.id` (ID ของกลุ่มจะติดลบ) |
| **Email** | Office 365: `smtp.office365.com` port 587 STARTTLS (ต้องเปิด SMTP AUTH ให้ mailbox) · Gmail: `smtp.gmail.com` 587 ใช้ App Password · Relay ภายในองค์กร: port 25 security = none |
| **LINE** | LINE Notify ปิดบริการแล้วตั้งแต่ 31 มี.ค. 2025 ให้ใช้ LINE Official Account + Messaging API แทน โดยใส่ Channel access token (long-lived) และ userId หรือ groupId |
| **Teams** | ในช่องที่ต้องการ: `…` → Workflows → "Post to a channel when a webhook request is received" แล้วคัดลอก URL มาวาง |
| **Slack** | Incoming Webhook URL |
| **Webhook / SMS** | ส่ง POST JSON ที่มีฟิลด์ `event, site, status, title, detail, time, text, downtime_sec` |

## ข้อควรรู้ (สำคัญ)

- **ตอนเน็ตล่ม ข้อความแจ้งเตือนจะยังออกไปไม่ได้** เพราะทุกช่องทางต้องใช้อินเทอร์เน็ต โปรแกรมจะเก็บข้อความไว้ในคิว แล้วส่งอัตโนมัติเมื่อเน็ตกลับมา (ข้อความจะมีหมายเหตุ "ส่งล่าช้า") ถ้าต้องการให้ได้รับแจ้งเตือน *ระหว่าง* ที่ล่ม มี 2 ทางเลือก
  1. ติดตั้งบนเครื่องที่มีเน็ตสำรอง (4G/Router สำรอง) โดยให้ route ไปยัง Telegram/LINE ผ่านเส้นสำรอง
  2. ใช้ SMTP Relay ภายในองค์กร (Email ภายในยังส่งได้แม้เน็ตออกนอกล่ม) หรือใช้ Webhook ไปยัง SMS Gateway ภายใน
- Firewall บางรุ่นบล็อก ICMP ไปยัง Gateway ถ้า Gateway ขึ้น "ไม่ตอบ" ตลอดทั้งที่เน็ตใช้ได้ ให้เอาเครื่องหมายออกจากช่อง "ตรวจ Ping Gateway" หรือใส่ IP Gateway ที่ ping ได้เอง
- ถ้า Firewall ทำ SSL Inspection แล้วการตรวจเว็บล้มเหลวด้วย error เรื่อง certificate ให้ปิดช่อง "ตรวจใบรับรอง SSL"
- ถ้าองค์กรบังคับใช้ Proxy ให้ใส่ "HTTP Proxy" (เพราะบัญชี SYSTEM ไม่ได้ใช้ Proxy ของผู้ใช้)
- ถ้าต้องการเปิด Dashboard จากเครื่องอื่น ให้ตั้ง Bind = `0.0.0.0` **พร้อมตั้งรหัสผ่าน** แล้วเปิด Windows Firewall:
  `netsh advfirewall firewall add rule name="NetWatch" dir=in action=allow protocol=TCP localport=8080`
  จากนั้นรัน `restart.bat`

## ไฟล์และคำสั่ง

| ไฟล์ | หน้าที่ |
|---|---|
| `C:\NetWatch\config.json` | ค่าตั้งทั้งหมด (แก้ผ่าน Dashboard ได้) |
| `C:\NetWatch\logs\netwatch.log` | Log การทำงาน (หมุนไฟล์อัตโนมัติ) |
| `C:\NetWatch\logs\events.csv` | ประวัติ ALERT / WARNING / RECOVERY (เปิดด้วย Excel ได้) |
| `restart.bat` | รีสตาร์ทโปรแกรม |
| `uninstall.bat` | ถอนการติดตั้ง |

คำสั่งสำหรับทดสอบ (เปิด Command Prompt ที่ `C:\NetWatch`)

```
python netwatch.py --once         ตรวจ 1 รอบแล้วแสดงผลเป็น JSON
python netwatch.py --test-alert   ส่งข้อความทดสอบไปทุกช่องทางที่เปิดใช้งาน
```
