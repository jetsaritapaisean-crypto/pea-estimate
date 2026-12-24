# PEA Estimate Backend (เริ่มต้น)

ชุดนี้เป็น Backend API เริ่มต้นสำหรับนำขึ้น Render และเชื่อม Neon PostgreSQL

## API ที่มี
- `GET /api/health` ตรวจสอบการเชื่อมต่อฐานข้อมูล
- `GET /api/projects` ดูรายการโครงการ (ไม่ต้อง Login)
- `POST /api/projects` สร้างโครงการ (ไม่ต้อง Login)
- `GET /api/projects/{id}` ดูรายละเอียดโครงการ
- `PUT /api/projects/{id}` แก้ไขโครงการ พร้อมตรวจสอบ version ป้องกันการเขียนทับ
- `DELETE /api/projects/{id}` ลบโครงการ
- `POST /api/admin/login` เข้าสู่ระบบ Admin
- `GET /api/admin/audit` ดูประวัติ (ต้องใช้ Admin token)

## Environment Variables ใน Render
- `DATABASE_URL` = Connection String จาก Neon (เก็บเป็น Secret ห้ามเผยแพร่)
- `ADMIN_USERNAME` = ชื่อผู้ดูแล เช่น admin
- `ADMIN_PASSWORD_HASH` = hash ของรหัสผ่าน (ห้ามใส่รหัสผ่านตรง ๆ)
- `JWT_SECRET` = สุ่มค่ายาวและคาดเดายาก
- `FRONTEND_ORIGIN` = URL เว็บไซต์ GitHub Pages

## สำคัญ
1. นี่คือ Backend รุ่นเริ่มต้น ไม่ใช่โปรแกรมประมาณการฉบับสมบูรณ์
2. ยังไม่ได้เชื่อมหน้าจอเดิม, ฐานข้อมูลวัสดุ, สูตรคำนวณ และส่งออก Excel
3. ผู้ใช้ทั่วไปไม่ต้อง Login จึงบันทึกได้เพียง client ID ที่ส่งมาจากหน้าเว็บ ไม่สามารถยืนยันตัวบุคคลจริงได้
4. ก่อนเปิดใช้งานจริงต้องเพิ่มมาตรการป้องกันการใช้งานผิดวัตถุประสงค์, rate limiting, backup และตรวจสอบสิทธิ์การแก้ไข/ลบ
5. ตั้งค่า `DATABASE_URL` เป็น Neon pooled connection string ใน Render Environment ห้าม commit ลง GitHub
6. ตารางจะถูกสร้างเมื่อเรียก init_db; ก่อนใช้งานจริงให้รัน `python -c "from app import init_db; init_db()"` ในขั้นตอน release หรือใช้ migration ที่เหมาะสม
