# -*- coding: utf-8 -*-
from pyrevit import forms
from Autodesk.Revit.DB import BuiltInCategory

class SplitMergeView(forms.WPFWindow):
    def __init__(self, xaml_file, selected_elements, mode):
        forms.WPFWindow.__init__(self, xaml_file)
        
        self.selected_elements = selected_elements
        self.is_accepted = False
        self.mode = mode
        
        self.update_stats()
        self.BtnExecute.Click += self.on_execute_click
        
    def update_stats(self):
        wall_count = 0
        col_count = 0
        
        for elem in self.selected_elements:
            try:
                cat = getattr(elem, 'Category', None)
                if cat:
                    name = cat.Name
                    if "Wall" in name or "Tường" in name:
                        wall_count += 1
                    elif "Column" in name or "Cột" in name:
                        col_count += 1
            except:
                pass
                
        total = wall_count + col_count
        self.LblTotal.Text = u"Tổng cộng: {} đối tượng".format(total)
        self.LblWalls.Text = u"- Tường (Walls): {}".format(wall_count)
        self.LblColumns.Text = u"- Cột (Columns): {}".format(col_count)
        
        if self.mode == "split":
            self.LblTitle.Text = u"TÁCH ĐỐI TƯỢNG THEO TẦNG"
            self.LblDesc.Text = u"Hành động: Cắt các Tường/Cột thành nhiều đoạn nhỏ tại mỗi Level đi qua chúng, đồng thời giữ nguyên Offset ở đỉnh và đáy của đối tượng gốc."
            self.BtnExecute.Content = u"TÁCH NGAY (SPLIT)"
            self.BtnExecute.Background = __import__("System").Windows.Media.Brushes.Orange
        else:
            self.LblTitle.Text = u"GỘP ĐỐI TƯỢNG THEO TẦNG"
            self.LblDesc.Text = u"Hành động: Nối các đoạn Tường/Cột rời rạc đang chọn thành một đối tượng duy nhất kéo dài từ dưới lên trên."
            self.BtnExecute.Content = u"GỘP NGAY (MERGE)"
            self.BtnExecute.Background = __import__("System").Windows.Media.Brushes.DodgerBlue
            
    def on_execute_click(self, sender, args):
        self.is_accepted = True
        self.Close()