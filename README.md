# HT Tool — pyRevit Extension

Bộ công cụ pyRevit phục vụ mô hình hóa Precast, triển khai bản vẽ kết cấu, quản lý Assembly / Revision Cloud / Drawing Register, xuất bảng tính Excel và tự động hóa Revit API (tương thích Revit 2022–2026+).

## Tác giả
- **Author:** Hai To ([@tohai771996-cpu](https://github.com/tohai771996-cpu))

## Cấu trúc thư mục
```text
HT Tool.extension/
├── startup.py                  # Tự vá pyRevit v7 WPF contrast & đăng ký dockable Sheet Browser
├── lib/
│   └── ht_core/                # Thư viện dùng chung (pyRevit tự thêm vào sys.path)
│       ├── revit_compat.py     # get_id_val (2022-2026+), get_type_name, safe_getattr, transaction
│       ├── wpf_utils.py        # load_xaml_string, patch_pyrevit_contrast, attach_listview_checkbox_click
│       ├── user_config.py      # Lưu cấu hình riêng từng máy tại %APPDATA%\HT_Tool\
│       └── logger.py           # Ghi log lỗi có traceback tại %TEMP%\ht_tool_logs\
├── tools/
│   └── verify_extension.py     # Kiểm tra tự động XAML BOM, </Window>, cú pháp IPy2.7, unit test ht_core
├── _archive/
│   └── legacy_tools/           # Lưu trữ Clone Shop Drawing v1 & v2.0 (không nạp lên Ribbon)
├── ResourcesXAML/              # Style & theme WPF dùng chung (UTF-8 No BOM)
└── HT Tool.Tab/                # 11 panel công cụ chính trên Ribbon Revit
```

## Các nhóm công cụ chính (8 Panel — xếp theo luồng làm việc Precast)
- **Precast Model Panel:** `Precast Model`, `bracing.stack` (`TagBracing`, `DimBracing`, `Copy Parameter`), `Copy Assembly Components`, `Clone Shop Drawing 3.0`.
- **Assembly Panel:** `asm1.stack` (`Create`, `Create Views`, `Disassemble`), `asm2.stack` (`Add Members`, `Remove Members`, `Auto Embeds`), `Assembly Manager` (Modeless 3 tab: Quản lý Assemblies, Kiểm soát Revision Clouds, Sổ Bản Vẽ / Drawing Register), `Rename Panels`, `Numbering`.
- **Precast Panel:** `Auto Dim Pro`, `Precast Tools` (`Dim Diagonal`, `Check Dim`, `CG Panel`, `Copy Paste 2D`, `Place Detail Group`, `Create Section`, `Duplicate View To Sheet`, `Match Viewport (Pick)`, `Shrink Precast`, `Auto Dim Column`, `Auto Dim (Classic)`, `Set Panel Elev`), `Flip Dim`.
- **Dim Panel:** `Dim.pulldown` (`Dim Grid & Level`, `Foundation`, `Beam`, `Column`, `Wall`), `Stagger Dim`.
- **Detailing & Model Panel:** `detail.stack` (`DrawSlabSolidEdges`, `Rebar 2D`, `Allow/Disallow Join`), `model.stack` (`Split`, `Merge`, `Convert Family`).
- **Alignment Panel:** `AlignRevitLink`, `tools.stack` (`AlignElements`, `BatchSheetCreator`, `MatchViewportAll`).
- **SettingView Panel:** `Sheet Browser` (dockable), `OverrideLinks`, `setting.stack` (`Grid&Cropview`, `OverrideInViews`, `ToggleGridLevelBubbles`), `CreateUncontrolled`.
- **Excel Panel:** `excel.stack` (`ExportSchedule`, `ImportSchedule`, `ExportDrawingRegister`).

## Lưu cấu hình theo từng máy trạm
Các tool lưu cấu hình (`ToggleJoin`, `DimGridLevel`, `Copy Parameter`, `DimBracing`, `TagBracing`, `Precast Model`) đọc giá trị mặc định từ file JSON trong repo nhưng **ghi thay đổi riêng của từng kỹ sư vào `%APPDATA%\HT_Tool\<tool>.json`**, tránh ghi đè cấu hình lẫn nhau khi dùng chung ổ `Z:`.

## Kiểm tra trước khi commit
```powershell
py tools/verify_extension.py
```
Kiểm tra toàn bộ `.xaml` (UTF-8 No BOM, XML hợp lệ, kết thúc `</Window>`), `.py` (tương thích IronPython 2.7), và unit test `lib/ht_core/`.
