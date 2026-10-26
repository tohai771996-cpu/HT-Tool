# -*- coding: utf-8 -*-
import os
from pyrevit import forms

class AlignView(forms.WPFWindow):
    def __init__(self, xaml_file):
        forms.WPFWindow.__init__(self, xaml_file)
        self.selected_mode = None
        
        self.BtnTop.Click += self.on_top
        self.BtnBottom.Click += self.on_bottom
        self.BtnLeft.Click += self.on_left
        self.BtnRight.Click += self.on_right
        self.BtnCenterH.Click += self.on_center_h
        self.BtnCenterV.Click += self.on_center_v

    def on_top(self, sender, args):
        self.selected_mode = u"Căn Trên (Top)"
        self.Close()
        
    def on_bottom(self, sender, args):
        self.selected_mode = u"Căn Dưới (Bottom)"
        self.Close()
        
    def on_left(self, sender, args):
        self.selected_mode = u"Căn Trái (Left)"
        self.Close()
        
    def on_right(self, sender, args):
        self.selected_mode = u"Căn Phải (Right)"
        self.Close()
        
    def on_center_h(self, sender, args):
        self.selected_mode = u"Căn Giữa Ngang (Center H)"
        self.Close()
        
    def on_center_v(self, sender, args):
        self.selected_mode = u"Căn Giữa Dọc (Center V)"
        self.Close()