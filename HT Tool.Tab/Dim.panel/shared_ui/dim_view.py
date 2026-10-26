# -*- coding: utf-8 -*-
from pyrevit import forms, script
from Autodesk.Revit import DB

class DimTypeWrapper(object):
    def __init__(self, dim_type):
        self.dim_type = dim_type
        # Sử dụng BuiltInParameter để lấy tên an toàn nhất cho Type
        try:
            param = dim_type.get_Parameter(DB.BuiltInParameter.SYMBOL_NAME_PARAM)
            self.Name = param.AsString() if param else dim_type.Name
        except:
            try:
                from pyrevit import revit
                self.Name = revit.query.get_name(dim_type)
            except:
                self.Name = "Unknown Dimension Type"

class DimView(forms.WPFWindow):
    def __init__(self, xaml_file, dim_types):
        forms.WPFWindow.__init__(self, xaml_file)
        
        self.config = script.get_config()
        
        # Load image dynamically
        try:
            import os
            import System
            from System.Windows.Media.Imaging import BitmapImage
            img_path = os.path.join(os.path.dirname(__file__), 'dim_layout.png')
            if os.path.exists(img_path):
                self.ImgLayout.Source = BitmapImage(System.Uri(img_path))
        except Exception as e:
            pass
            
        self.wrappers = [DimTypeWrapper(dt) for dt in dim_types]
        # Sắp xếp theo tên
        self.wrappers.sort(key=lambda w: w.Name)
        
        self.CmbDimTypes.ItemsSource = self.wrappers
        if self.wrappers:
            self.CmbDimTypes.SelectedIndex = 0
            
            # 1. Cố gắng khôi phục loại Dim đã dùng lần trước
            try:
                last_dim = getattr(self.config, 'dim_type_name', None)
            except:
                last_dim = None
                
            found = False
            if last_dim:
                for i, w in enumerate(self.wrappers):
                    if w.Name == last_dim:
                        self.CmbDimTypes.SelectedIndex = i
                        found = True
                        break
            
            # 2. Nếu không có, lấy mặc định của Project
            if not found:
                try:
                    from pyrevit import revit
                    doc = revit.doc
                    default_dim_id = doc.GetDefaultElementTypeId(DB.ElementTypeGroup.LinearDimensionType)
                    for i, w in enumerate(self.wrappers):
                        if w.dim_type.Id == default_dim_id:
                            self.CmbDimTypes.SelectedIndex = i
                            break
                except:
                    pass
        
        # Khôi phục Offset
        try:
            last_offset = getattr(self.config, 'dim_offset_mm', 1000.0)
        except:
            last_offset = 1000.0
        self.TxtOffset.Text = str(last_offset)
        
        # Khôi phục CheckBoxes
        try:
            self.ChkTop.IsChecked = getattr(self.config, 'dim_pos_top', True)
            self.ChkBottom.IsChecked = getattr(self.config, 'dim_pos_bottom', False)
            self.ChkLeft.IsChecked = getattr(self.config, 'dim_pos_left', False)
            self.ChkRight.IsChecked = getattr(self.config, 'dim_pos_right', True)
        except:
            pass
            
        self.BtnStart.Click += self.on_start
        self.BtnClose.Click += self.on_close
        
        self.is_start = False
        self.selected_dim_type = None
        self.offset_mm = 1000.0
        
        self.is_top = True
        self.is_bottom = False
        self.is_left = False
        self.is_right = True
        
    def on_start(self, sender, args):
        self.is_start = True
        wrapper = self.CmbDimTypes.SelectedItem
        if wrapper:
            self.selected_dim_type = wrapper.dim_type
            try:
                self.config.dim_type_name = wrapper.Name
            except:
                pass
        
        try:
            self.offset_mm = float(self.TxtOffset.Text.strip())
        except:
            self.offset_mm = 1000.0
            
        self.is_top = bool(self.ChkTop.IsChecked)
        self.is_bottom = bool(self.ChkBottom.IsChecked)
        self.is_left = bool(self.ChkLeft.IsChecked)
        self.is_right = bool(self.ChkRight.IsChecked)
            
        try:
            self.config.dim_offset_mm = self.offset_mm
            self.config.dim_pos_top = self.is_top
            self.config.dim_pos_bottom = self.is_bottom
            self.config.dim_pos_left = self.is_left
            self.config.dim_pos_right = self.is_right
            script.save_config()
        except:
            pass
            
        self.Close()
        
    def on_close(self, sender, args):
        self.Close()
