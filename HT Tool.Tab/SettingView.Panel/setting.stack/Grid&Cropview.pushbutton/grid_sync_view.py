# -*- coding: utf-8 -*-
from pyrevit import forms

class GridSyncView(forms.WPFWindow):
    def __init__(self, xaml_file, source_view, target_views):
        forms.WPFWindow.__init__(self, xaml_file)
        
        # Gán tên View mẫu
        self.TxtSourceView.Text = source_view.Name
        
        # Đổ dữ liệu vào ListBox
        self.ListTargetViews.ItemsSource = target_views
        
        # Chọn tất cả mặc định
        self.ListTargetViews.SelectAll()
        
        # Gán sự kiện cho Nút bấm
        self.BtnSync.Click += self.on_sync
        self.BtnClose.Click += self.on_close
        
        self.is_sync = False
        
    def on_sync(self, sender, args):
        self.is_sync = True
        self.Close()
        
    def on_close(self, sender, args):
        self.Close()
        
    def get_selected_views(self):
        # Trả về danh sách các view được user quét chọn trong ListBox
        return [v for v in self.ListTargetViews.SelectedItems]
