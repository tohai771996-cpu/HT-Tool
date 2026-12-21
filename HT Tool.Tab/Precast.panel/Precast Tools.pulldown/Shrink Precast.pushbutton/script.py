# -*- coding: utf-8 -*-
__title__ = "Shrink & Cut\nPrecast"
__doc__ = "Shrink and cut precast walls into segments with specified gaps."

import clr
import math
import sys
import System

clr.AddReference('PresentationCore')
clr.AddReference('PresentationFramework')
clr.AddReference('WindowsBase')

from pyrevit import revit, DB
from pyrevit.forms import WPFWindow, WarningBar
import pyrevit.forms as forms
from Autodesk.Revit.UI.Selection import ObjectType

from System.Windows.Media import Brushes, SolidColorBrush, Color
from System.Windows.Shapes import Rectangle, Line
from System.Windows.Controls import TextBlock, Canvas
from System.Windows import Thickness, HorizontalAlignment, VerticalAlignment

doc = revit.doc
uidoc = revit.uidoc

def calculate_segments(total_len, cut_mode, cut_val, justify_mode):
    segments = []
    
    if "Count" in cut_mode:
        count = int(cut_val)
        if count < 1: count = 1
        seg_len = total_len / count
        curr = 0.0
        for i in range(count):
            segments.append((curr, curr + seg_len))
            curr += seg_len
    else: # Length
        target_len = cut_val
        if target_len <= 0: target_len = 1.0
        
        if justify_mode == "Start":
            curr = 0.0
            while curr < total_len - 0.001:
                slen = target_len
                if curr + slen > total_len:
                    slen = total_len - curr
                segments.append((curr, curr + slen))
                curr += slen
                
        elif justify_mode == "End":
            curr = total_len
            while curr > 0.001:
                slen = target_len
                if curr - slen < 0:
                    slen = curr
                segments.insert(0, (curr - slen, curr))
                curr -= slen
                
        elif justify_mode == "Center":
            full_pieces = int(total_len / target_len)
            if full_pieces == 0:
                segments.append((0.0, total_len))
            else:
                leftover = total_len - (full_pieces * target_len)
                half_leftover = leftover / 2.0
                curr = 0.0
                if half_leftover > 0.001:
                    segments.append((curr, curr + half_leftover))
                    curr += half_leftover
                for i in range(full_pieces):
                    segments.append((curr, curr + target_len))
                    curr += target_len
                if curr < total_len - 0.001:
                    segments.append((curr, total_len))
                    
    return segments

# --- UI Class ---
class ShrinkPrecastWindow(WPFWindow):
    def __init__(self, xaml_file_name, wall_len_ft, wall_thick_ft):
        import os, codecs
        
        current_dir = os.path.dirname(__file__)
        while current_dir and not current_dir.lower().endswith('.extension'):
            parent = os.path.dirname(current_dir)
            if parent == current_dir: break
            current_dir = parent
            
        xaml_path = os.path.join(os.path.dirname(__file__), xaml_file_name)
        with codecs.open(xaml_path, 'r', 'utf-8') as f:
            xaml_str = f.read()
        xaml_str = xaml_str.replace('%EXTENSION_PATH%', current_dir)
        
        WPFWindow.__init__(self, xaml_str, literal_string=True)
        self.result = None
        self.wall_len_ft = wall_len_ft
        self.wall_thick_ft = wall_thick_ft
        self.Loaded += self.window_loaded

    def window_loaded(self, sender, e):
        self.draw_preview()

    def btn_close_click(self, sender, e):
        self.Close()

    def btn_shrink_only_click(self, sender, e):
        try:
            shrink_val = float(self.ShrinkDistText.Text)
            self.result = {
                "shrink_mm": shrink_val,
                "cut_mode": "None",
                "cut_value": 0.0,
                "justify": "Start"
            }
            self.Close()
        except ValueError:
            forms.alert(u"Vui lòng nhập số hợp lệ!")

    def btn_cut_apply_click(self, sender, e):
        try:
            shrink_val = float(self.ShrinkDistText.Text)
            cut_mode_str = "Count" if getattr(self.RbByCount, "IsChecked", False) else "Length"
            cut_val = float(self.CutValueText.Text)
            
            justify_str = "Start"
            if hasattr(self, 'RbJustifyCenter') and getattr(self.RbJustifyCenter, "IsChecked", False):
                justify_str = "Center"
            elif hasattr(self, 'RbJustifyEnd') and getattr(self.RbJustifyEnd, "IsChecked", False):
                justify_str = "End"
            
            self.result = {
                "shrink_mm": shrink_val,
                "cut_mode": cut_mode_str,
                "cut_value": cut_val,
                "justify": justify_str
            }
            self.Close()
        except ValueError:
            forms.alert(u"Vui lòng nhập số hợp lệ!")

    def cs_mode_changed(self, sender, e):
        if not hasattr(self, 'CutValueLabel'):
            return
        
        is_count = getattr(self.RbByCount, "IsChecked", False)
        if is_count:
            self.CutValueLabel.Text = u"Số lượng (Segments):"
            self.CutValueText.Text = "3"
            if hasattr(self, 'JustifyPanel'):
                self.JustifyPanel.Visibility = System.Windows.Visibility.Collapsed
        else:
            self.CutValueLabel.Text = u"Chiều dài mục tiêu (mm):"
            self.CutValueText.Text = "2000"
            if hasattr(self, 'JustifyPanel'):
                self.JustifyPanel.Visibility = System.Windows.Visibility.Visible
        
        self.draw_preview()

    def inputs_changed(self, sender, e):
        self.draw_preview()
        
    def canvas_size_changed(self, sender, e):
        self.draw_preview()

    def draw_preview(self):
        if not hasattr(self, 'preview_canvas'): return
        
        canvas = self.preview_canvas
        canvas.Children.Clear()
        
        c_width = canvas.ActualWidth
        c_height = canvas.ActualHeight
        
        if c_width <= 0 or c_height <= 0:
            return
            
        try:
            shrink_mm = float(self.ShrinkDistText.Text)
            cut_val = float(self.CutValueText.Text)
        except:
            return # ignore invalid inputs during typing
            
        shrink_ft = shrink_mm / 304.8
        total_len_ft = self.wall_len_ft
        
        cut_mode_str = "Count" if getattr(self.RbByCount, "IsChecked", False) else "Length"
        
        justify_str = "Start"
        if hasattr(self, 'RbJustifyCenter') and getattr(self.RbJustifyCenter, "IsChecked", False):
            justify_str = "Center"
        elif hasattr(self, 'RbJustifyEnd') and getattr(self.RbJustifyEnd, "IsChecked", False):
            justify_str = "End"
            
        # Calculate segments
        cut_val_ft = cut_val
        if cut_mode_str == "Length":
            cut_val_ft = cut_val / 304.8
            
        segments_ft = calculate_segments(total_len_ft, cut_mode_str, cut_val_ft, justify_str)
        count = len(segments_ft)
        
        # Drawing metrics
        margin_x = 40.0
        margin_y = 60.0
        available_w = c_width - margin_x * 2
        
        if available_w <= 0: return
        
        scale_x = available_w / total_len_ft
        
        # Draw base line representing total length
        base_line = Line()
        base_line.X1 = margin_x
        base_line.Y1 = c_height / 2 + 40
        base_line.X2 = c_width - margin_x
        base_line.Y2 = c_height / 2 + 40
        base_line.Stroke = Brushes.Gray
        base_line.StrokeThickness = 2
        dashes = System.Windows.Media.DoubleCollection()
        dashes.Add(2.0)
        dashes.Add(2.0)
        base_line.StrokeDashArray = dashes
        canvas.Children.Add(base_line)
        
        # Draw total dimension
        total_dim = TextBlock()
        total_dim.Text = u"Tổng chiều dài: {} mm".format(int(total_len_ft * 304.8))
        total_dim.Foreground = Brushes.Gray
        total_dim.FontSize = 14
        Canvas.SetLeft(total_dim, c_width / 2 - 80)
        Canvas.SetTop(total_dim, base_line.Y1 + 10)
        canvas.Children.Add(total_dim)

        wall_draw_height = 80.0
        wall_y = c_height / 2 - wall_draw_height / 2
        
        # Draw segments
        for i in range(count):
            seg_start_ft, seg_end_ft = segments_ft[i]
            
            # shrink applied
            draw_start_ft = seg_start_ft + (shrink_ft / 2)
            draw_end_ft = seg_end_ft - (shrink_ft / 2)
            
            draw_len_ft = draw_end_ft - draw_start_ft
            if draw_len_ft <= 0: continue
            
            # map to canvas
            x = margin_x + draw_start_ft * scale_x
            w = draw_len_ft * scale_x
            
            rect = Rectangle()
            rect.Width = w
            rect.Height = wall_draw_height
            rect.Fill = SolidColorBrush(Color.FromArgb(100, 100, 150, 250))
            rect.Stroke = Brushes.DarkBlue
            rect.StrokeThickness = 2
            
            Canvas.SetLeft(rect, x)
            Canvas.SetTop(rect, wall_y)
            canvas.Children.Add(rect)
            
            # Segment dimension
            seg_dim = TextBlock()
            seg_dim.Text = "{} mm".format(int(draw_len_ft * 304.8))
            seg_dim.Foreground = Brushes.Black
            seg_dim.FontSize = 12
            seg_dim.FontWeight = System.Windows.FontWeights.Bold
            
            seg_dim.Measure(System.Windows.Size(float('inf'), float('inf')))
            text_w = seg_dim.DesiredSize.Width
            
            Canvas.SetLeft(seg_dim, x + w/2 - text_w/2)
            Canvas.SetTop(seg_dim, wall_y - 25)
            canvas.Children.Add(seg_dim)
            
            # Draw Gap dimension if not last segment
            if i < count - 1:
                gap_x = x + w
                gap_w = shrink_ft * scale_x
                
                gap_rect = Rectangle()
                gap_rect.Width = gap_w
                gap_rect.Height = wall_draw_height
                gap_rect.Fill = SolidColorBrush(Color.FromArgb(50, 255, 100, 100))
                
                Canvas.SetLeft(gap_rect, gap_x)
                Canvas.SetTop(gap_rect, wall_y)
                canvas.Children.Add(gap_rect)
                
                gap_dim = TextBlock()
                gap_dim.Text = "{}".format(int(shrink_ft * 304.8))
                gap_dim.Foreground = Brushes.Red
                gap_dim.FontSize = 10
                
                gap_dim.Measure(System.Windows.Size(float('inf'), float('inf')))
                gw = gap_dim.DesiredSize.Width
                
                Canvas.SetLeft(gap_dim, gap_x + gap_w/2 - gw/2)
                Canvas.SetTop(gap_dim, wall_y + wall_draw_height + 5)
                canvas.Children.Add(gap_dim)

# --- Main Logic ---
def main():
    selection = revit.get_selection()
    walls = [el for el in selection if isinstance(el, DB.Wall)]
    
    if not walls:
        with WarningBar(title=u"Chọn một bức tường để xem trước (Preview)"):
            try:
                ref = uidoc.Selection.PickObject(ObjectType.Element, u"Chọn Tường")
                if ref:
                    walls = [doc.GetElement(ref)]
            except:
                return # user cancelled
                
    if not walls:
        forms.alert(u"Không có bức tường nào được chọn.")
        return

    # Use first wall for preview
    preview_wall = walls[0]
    loc_curve = preview_wall.Location
    if not isinstance(loc_curve, DB.LocationCurve) or not isinstance(loc_curve.Curve, DB.Line):
        forms.alert(u"Vui lòng Chọn Tường thẳng (Line).")
        return
        
    wall_len_ft = loc_curve.Curve.Length
    wall_thick_ft = preview_wall.WallType.Width

    # 1. Show UI
    window = ShrinkPrecastWindow("ui.xaml", wall_len_ft, wall_thick_ft)
    window.ShowDialog()
    
    if not window.result:
        return
        
    settings = window.result
    shrink_ft = settings["shrink_mm"] / 304.8
    cut_mode = settings["cut_mode"]
    cut_val = settings["cut_value"]
    justify_mode = settings.get("justify", "Start")
    
    # 2. Process Walls
    from System.Collections.Generic import List
    
    with revit.Transaction("Shrink & Cut Precast Walls"):
        for wall in walls:
            loc_curve = wall.Location
            if not isinstance(loc_curve, DB.LocationCurve):
                continue
                
            curve = loc_curve.Curve
            if not isinstance(curve, DB.Line):
                print("Skipped non-linear wall: {}".format(wall.Id))
                continue
                
            p1 = curve.GetEndPoint(0)
            p2 = curve.GetEndPoint(1)
            direction = (p2 - p1).Normalize()
            total_len = curve.Length
            
            # Calculate segments
            new_curves = []
            
            if "None" in cut_mode:
                # Shrink Only
                if total_len > shrink_ft:
                    n_start = p1 + direction * (shrink_ft / 2)
                    n_end = p2 - direction * (shrink_ft / 2)
                    new_curves.append(DB.Line.CreateBound(n_start, n_end))
            else:
                cut_val_ft = cut_val
                if "Length" in cut_mode:
                    cut_val_ft = cut_val / 304.8
                    
                segments_ft = calculate_segments(total_len, cut_mode, cut_val_ft, justify_mode)
                        
                for (seg_start_ft, seg_end_ft) in segments_ft:
                    seg_start_pt = p1 + direction * seg_start_ft
                    seg_end_pt = p1 + direction * seg_end_ft
                    
                    s_start = seg_start_pt + direction * (shrink_ft / 2)
                    s_end = seg_end_pt - direction * (shrink_ft / 2)
                    
                    if s_start.DistanceTo(s_end) > 0.1:
                        new_curves.append(DB.Line.CreateBound(s_start, s_end))
            
            if not new_curves:
                continue
                
            # Apply changes
            loc_curve.Curve = new_curves[0]
            
            for i in range(1, len(new_curves)):
                copied_ids = DB.ElementTransformUtils.CopyElement(doc, wall.Id, DB.XYZ.Zero)
                for new_id in copied_ids:
                    new_wall = doc.GetElement(new_id)
                    new_loc = getattr(new_wall, "Location", None) if new_wall else None
                    if new_loc and hasattr(new_loc, "Curve"):
                        new_loc.Curve = new_curves[i]

if __name__ == '__main__':
    main()
