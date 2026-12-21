export const PAGE_SIZE = 50;
export const BANGKOK_OFFSET_MS = 25200000;
export const POLL_INTERVAL_MS = 2200;
export const DAY_MS = 86400000;

export const STATUS_NAMES = Object.freeze({
  success: "สำเร็จ",
  running: "กำลังดึงข้อมูล",
  adapter_broken: "ตัวอ่านผิดปกติ",
  source_unavailable: "เข้าถึงไม่ได้",
  interrupted: "หยุดกลางคัน",
  pass: "ผ่าน",
  warning: "ควรตรวจสอบ",
  error: "ผิดพลาด",
  parse_failed: "อ่านค่าไม่ได้",
  not_published: "ไม่ประกาศ",
  not_applicable: "ไม่เกี่ยวข้อง",
  conflict: "ข้อมูลขัดกัน",
  added: "เพิ่มราคาใหม่",
  increase: "ราคาขึ้น",
  adjustments: "ราคาขึ้นหรือลง",
  decrease: "ราคาลง",
  scheduled: "ประกาศล่วงหน้า",
  removed: "ราคาหาย",
  restored: "ราคากลับมา",
  new_model: "โมเดลใหม่",
  removed_model: "โมเดลหาย",
  lifecycle_changed: "เปลี่ยนสถานะ",
  field_changed: "ข้อมูลเปลี่ยน",
  price_changed: "ราคาเปลี่ยน",
});

export const PAGE_NAMES = Object.freeze({
  home: "ภาพรวม",
  models: "ตารางโมเดล",
  events: "ประวัติราคา",
  changes: "การเปลี่ยนแปลง",
  runs: "สถานะการทำงาน",
  detail: "รายละเอียดโมเดล",
});

export const NAV_PAGES = Object.freeze(["home", "models", "events", "changes", "runs"]);

export const NAV_ICONS = Object.freeze([
  "M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
  "M3 4h18v16H3zM3 10h18M3 15h18M10 4v16",
  "M3 3v17h18M6 15l5-5 4 3 6-8M16 5h5v5",
  "M3 7h17l-4-4M21 17H4l4 4",
  "M2 12h5l3-9 4 18 3-9h5",
]);

export const FIELD_NAMES = Object.freeze({
  model_ids: "รหัสโมเดล",
  redirect_to: "ปลายทาง redirect",
  cutoff_status: "สถานะ cutoff",
  precision: "ความละเอียด",
  kind: "ชนิด",
  reason: "เหตุผล",
  model_id: "Model ID",
  vendor: "ผู้ให้บริการ",
  display_name: "ชื่อโมเดล",
  category: "ประเภท",
  lifecycle: "สถานะรุ่น",
  earliest_shutdown_date: "วันที่อาจปิดเร็วที่สุด",
  confirmed_shutdown_date: "วันปิดที่ยืนยันแล้ว",
  replacement_models: "รุ่นทดแทน",
  context_window: "Context",
  max_input_tokens: "Max input",
  max_output_tokens: "Max output",
  max_output_tokens_default: "Max output (ค่าเริ่มต้น)",
  knowledge_cutoff: "Knowledge cutoff",
  reasoning: "Thinking",
  validation: "ผลตรวจ",
  input: "Input",
  output: "Output",
  cache_read: "Cache read",
  field: "รายการ",
  value: "ค่า",
  event: "เหตุการณ์",
  old_amount_usd: "เดิม (USD)",
  new_amount_usd: "ใหม่ (USD)",
  change_pct: "เปลี่ยนแปลง",
  component: "ส่วนประกอบ",
  condition: "เงื่อนไข",
  amount_usd: "ราคา (USD)",
  unit: "หน่วย",
  service_tier: "Tier",
  effective_from: "เริ่มใช้",
  effective_to: "สิ้นสุด",
  region: "ภูมิภาค",
  detected_at: "ตรวจพบ",
  vendor_effective_date: "วันที่มีผล",
  last_seen_old_at: "พบราคาเดิมล่าสุด",
  change: "ประเภท",
  old_value: "ค่าเดิม",
  new_value: "ค่าใหม่",
  started: "เริ่มงาน",
  finished: "เสร็จสิ้น",
  status: "สถานะ",
  source: "แหล่งข้อมูล",
  url: "URL",
  seconds: "วินาที",
  warnings: "คำเตือน",
  errors: "ข้อผิดพลาด",
  model_errors: "โมเดลที่ผิดพลาด",
  source_errors: "ข้อผิดพลาดรายแหล่ง",
  models: "โมเดล",
  error: "รายละเอียด",
  fetched_at: "เวลาดึง",
  trigger: "วิธีเริ่ม",
  redacted: "ปิดบังข้อมูล",
  raw_value: "ข้อความราคา",
  free_tier: "Free Tier",
  aliases: "Alias",
  raw_unit: "หน่วยเดิม",
  raw_label: "หัวข้อเดิม",
  run_id: "รอบการทำงาน",
  messages: "ผลตรวจโดยละเอียด",
  price_scope: "ขอบเขตราคา",
  basis_evidence: "อ้างอิงฐานราคา",
  old_basis_evidence: "อ้างอิงฐานราคาเดิม",
  new_basis_evidence: "อ้างอิงฐานราคาใหม่",
});

export const TIME_WINDOW_NAMES = Object.freeze({
  off_peak: "Off-peak",
  peak: "Peak",
});

export const COMPONENT_NAMES = Object.freeze({
  input: "Input",
  output: "Output",
  cache_read: "Cache read",
  cache_write: "Cache write",
  cache_storage: "Cache storage",
  image_input: "Image input",
  image_output: "Image output",
  image: "Image",
  video: "Video",
  tool_call: "Tool call",
  other: "อื่นๆ",
});

export const TIER_NAMES = Object.freeze({
  standard: "Standard",
  batch: "Batch",
  flex: "Flex",
  priority: "Priority",
  fast: "Fast",
  ultrafast: "Ultrafast",
  contributor: "Contributor",
});

export const UNIT_NAMES = Object.freeze({
  per_1m_tokens: "/ 1M tokens",
  per_1m_tokens_per_hour: "/ 1M tokens / ชม.",
  per_call: "/ ครั้ง",
  per_image: "/ ภาพ",
  per_second: "/ วินาที",
  per_container_hour: "/ container / ชม.",
  per_session: "/ session",
  per_post: "/ โพสต์",
  per_profile: "/ โปรไฟล์",
  per_20m_block: "/ 20M block",
});

export const CONDITION_KEYS = Object.freeze({
  prompt_tokens: "prompt",
  background_window_hours: "งานเบื้องหลัง (ชั่วโมง)",
  endpoint: "ปลายทาง",
  time_window: "ช่วงเวลา",
  time_window_schedule: "ตารางเวลา",
  tool: "tool",
  search_type: "รูปแบบค้นหา",
  item: "รายการ",
  cache_ttl: "cache_ttl",
  mode: "โหมด",
  modality: "สื่อ",
  resolution: "ความละเอียด",
  input_has_video: "มีวิดีโอใน input",
  free_quota: "โควตาฟรี",
  promotion: "โปรโมชัน",
  direction: "ทิศทาง",
  size_gb: "ขนาด (GB)",
  session_minutes: "ระยะเวลา (นาที)",
  note: "หมายเหตุ",
  billing_tier: "ระดับชำระเงิน",
});

export const REASONING_CONTROL_NAMES = Object.freeze({
  effort: "effort",
  level: "level",
  toggle: "เปิด/ปิดได้ (toggle)",
  always_on: "เปิดตลอด (always_on)",
  budget: "กำหนด budget",
  none: "ไม่รองรับ (none)",
});

export const DEPRECATION_FIELDS = Object.freeze([
  "earliest_shutdown_date",
  "confirmed_shutdown_date",
  "replacement_models",
]);

export const DATE_FIELDS = Object.freeze([
  "started",
  "finished",
  "fetched_at",
  "detected_at",
  "last_seen_old_at",
]);
