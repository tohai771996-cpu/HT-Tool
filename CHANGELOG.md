# Changelog — HT Tool Extension

## v2.0.0 (2026-12-21)

### Ribbon, Hotfix & Version Hygiene
- Làm gọn Ribbon **11 → 8 panel** theo đúng luồng làm việc Precast (`HT Tool.Tab/bundle.yaml`, thêm `bracing.stack`, `model.stack`, `excel.stack`, chuyển `Numbering` vào `Assembly.panel`).
- Vá lỗi `LocationPoint` crash trong `Precast Model` (`WallCurveSelectionFilter` + thông báo tiếng Việt) và bổ sung guard `LocationCurve` cho `DimBracing`, `Dim/Wall`, `Dim/Beam`, `Shrink Precast`.
- Bổ sung `"version": "2.0.0"` trong `extension.json` và cập nhật `README.md` khớp bố cục 8 panel mới.

### Đợt 3 — Lưu trữ legacy, dọn bundle & gom contrast patch
- Chuyển `Clone Shop Drawing` v1 & v2.0 vào `_archive/legacy_tools/` (giữ `v3.0` làm chuẩn duy nhất trên Ribbon, giảm ~8.728 dòng code cũ khỏi vùng nạp pyRevit).
- Xóa mục chết `- Auto Place` (`Precast.panel/bundle.yaml`) và `- Auto Place Tubes` (`Precast Tools.pulldown/bundle.yaml`).
- Xóa `ToggleGridLevelBubbles/user_config.json` không còn sử dụng.
- Đổi tên hiển thị `Precast Tools.pulldown/Match Viewport All` thành **`Match Viewport (Pick)`** để phân biệt rõ với `Alignment.panel/MatchViewportAll` (`Đồng Bộ All Elements`).
- Gom 16 chỗ lặp `apply_contrast_foregrounds` (`startup.py`, `sheet_browser_core.py` và 14 script) về dùng chung `ht_core.wpf_utils.patch_pyrevit_contrast()`.
- Cập nhật `README.md`, thêm `CHANGELOG.md`, bỏ qua `_archive/` trong `tools/verify_extension.py`.

### Đợt 2 — Cấu hình `%APPDATA%` & tách module `Assembly Manager`
- Chuyển cấu hình 6 tool (`ToggleJoin`, `DimGridLevel`, `Copy Parameter`, `DimBracing`, `TagBracing`, `Precast Model`) sang `%APPDATA%\HT_Tool\` qua `ht_core.user_config` (vẫn đọc file default cũ trong repo).
- Tách `Assembly Manager/script.py` (**3.821 → 1.236 dòng**) thành 4 module trong `Assembly.panel/shared_ui/` (`asm_models.py`, `rev_cloud_audit.py`, `asm_tab_revision.py`, `asm_tab_register.py`), giữ nguyên 1 nút Ribbon & 1 cửa sổ 3 tab.

### Đợt 1 — Dọn rác, chuẩn hóa XAML & nền `lib/ht_core/`
- Xóa 11 file backup/log/patch thừa (`*.bak*`, `*_backup*.py`, `update_dim_scripts.py`, `patch.py`, `copy_components_last.log`) và cập nhật `.gitignore`.
- Chuẩn hóa UTF-8 No BOM cho 19 file XAML và 3 file Python; cắt dòng trắng thừa sau `</Window>` trên 21 file XAML.
- Tạo thư viện dùng chung `lib/ht_core/` (`revit_compat`, `wpf_utils`, `user_config`, `logger`).
- Tạo script kiểm tra tự động `tools/verify_extension.py`.

### Tab 3 `Assembly Manager` (trước Đợt 1)
- Bổ sung Gán / Tạo mới / Gỡ Revision hàng loạt trên cả Sheet Thường & Sheet Assembly (bảo vệ Revision gắn `RevisionCloud`).
- Bổ sung lọc `Chỉ xem đã chọn` và vá vòng lặp vô hạn WPF bằng `Primitives.ButtonBase.ClickEvent`.
