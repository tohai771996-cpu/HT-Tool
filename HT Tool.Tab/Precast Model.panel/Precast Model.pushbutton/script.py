# -*- coding: utf-8 -*-
from pyrevit import revit, DB, UI, forms
import json, os, codecs, math, traceback
import System
from System.Windows.Shapes import Rectangle, Ellipse, Line
from System.Windows.Media import Brushes, SolidColorBrush, Colors, Color
from System.Windows.Controls import Canvas, TextBlock

doc = revit.doc
uidoc = revit.uidoc

def mm_to_ft(mm): return mm / 304.8

def get_recess_data_from_bbox(recess_elem, face_dir):
    bbox = recess_elem.get_BoundingBox(None)
    if not bbox: return None, None, None, None
    min_pt = bbox.Min; max_pt = bbox.Max
    width = max_pt.X - min_pt.X; height = max_pt.Z - min_pt.Z; depth = max_pt.Y - min_pt.Y
    center_z = (max_pt.Z + min_pt.Z) / 2.0
    return width, height, depth, center_z

def round_up_to_multiple(val, multiple=100):
    if multiple == 0: return val
    return int(math.ceil(val / float(multiple))) * multiple

def round_down_to_multiple(val, multiple=100):
    if multiple == 0: return val
    return int(math.floor(val / float(multiple))) * multiple

def project_pt_on_face(pt, face_normal, face_origin):
    if face_normal and face_origin:
        dist = (pt - face_origin).DotProduct(face_normal)
        return pt - face_normal.Multiply(dist)
    return pt

def get_largest_face(solid, match_normal):
    largest_face = None
    max_area = -1
    for face in solid.Faces:
        if isinstance(face, DB.PlanarFace):
            if face.FaceNormal.IsAlmostEqualTo(match_normal) and face.Area > max_area:
                max_area = face.Area
                largest_face = face
    return largest_face

def compute_ferrule_positions(L_start, L_end, p0, direction, f_start_mm, f_end_mm, f_spacing_mm):
    pts = []
    f_start_ft = mm_to_ft(f_start_mm); f_end_ft = mm_to_ft(f_end_mm); f_spacing_ft = mm_to_ft(f_spacing_mm)
    first_pt = p0 + direction * f_start_ft
    pts.append(first_pt)
    curr_t_ft = f_start_ft
    while (curr_t_ft + f_spacing_ft + f_end_ft) <= (L_end - L_start) + 0.001:
        curr_t_ft += f_spacing_ft
        pts.append(p0 + direction * curr_t_ft)
    last_t_ft = (L_end - L_start) - f_end_ft
    if pts and abs(curr_t_ft - last_t_ft) > 0.001:
        pts.append(p0 + direction * last_t_ft)
    return pts

class FamilyItem(object):
    def __init__(self, fs, name):
        self.fs = fs; self._name = name
    @property
    def Name(self): return self._name

def setup_cmb(cmb, items_list):
    cmb.ItemsSource = items_list
    cmb.DisplayMemberPath = "Name"
    if items_list: cmb.SelectedIndex = 0

def restore_cmb(cmb, target_name):
    if not target_name: return
    for i, item in enumerate(cmb.ItemsSource):
        if item.Name == target_name:
            cmb.SelectedIndex = i
            break

def set_x_dimension(inst, val_ft):
    for p_name in ['X dimenstion', 'X_Dimension', 'X dimension']:
        param = inst.LookupParameter(p_name)
        if param and not param.IsReadOnly:
            try:
                param.Set(val_ft)
                break
            except: pass

class MySelectionFilter(UI.Selection.ISelectionFilter):
    def AllowElement(self, elem): return True
    def AllowReference(self, ref, pos): return False

class WallCurveSelectionFilter(UI.Selection.ISelectionFilter):
    def AllowElement(self, elem):
        if elem is None:
            return False
        try:
            return isinstance(elem.Location, DB.LocationCurve)
        except Exception:
            return False
    def AllowReference(self, ref, pos): return False

class PrecastModelWindow(forms.WPFWindow):
    def __init__(self, xaml_file_name, target_wall, target_recess):
        forms.WPFWindow.__init__(self, xaml_file_name)
        self.target_wall = target_wall
        self.target_recess = target_recess
        self.continue_running = False
        
        bbox = target_wall.get_BoundingBox(None)
        if not isinstance(target_wall.Location, DB.LocationCurve):
            raise ValueError(u"Đối tượng đã chọn không phải Tường/cấu kiện dạng đường (LocationCurve).")
        loc_curve = target_wall.Location.Curve
        self.wall_L_ft = loc_curve.Length; self.wall_L_mm = self.wall_L_ft * 304.8
        self.wall_bottom_z = bbox.Min.Z; self.wall_H_ft = bbox.Max.Z - bbox.Min.Z
        self.wall_H_mm = self.wall_H_ft * 304.8
        
        self.recess_z_mm = 150
        if target_recess:
            w, h, d, c_z = get_recess_data_from_bbox(target_recess, DB.XYZ(0,1,0))
            if c_z is not None: self.recess_z_mm = (c_z - self.wall_bottom_z) * 304.8

        self.config_path = os.path.join(os.path.dirname(__file__), 'config.json')
        self.load_families(); self.load_config(); self.setup_events()
        self.Loaded += self.on_window_loaded
        self.PreviewCanvas.SizeChanged += self.on_canvas_size_changed

    def setup_events(self):
        tbs = [self.TxtGroutOffset, self.TxtVoidOffset, self.TxtTopLifterOffset, self.TxtEdgeLifterOffset, self.TxtFerruleOffset, 
               self.TxtGroutQty, self.TxtGroutSpacing, self.TxtGroutEdgeL, self.TxtGroutEdgeR, self.TxtVoidQty, self.TxtVoidSpacing, self.TxtVoidEdgeL, self.TxtVoidEdgeR, 
               self.TxtTopLifterDist, self.TxtEdgeLifterDist, self.TxtTopLifterQty, self.TxtEdgeLifterQty,
               self.TxtFerruleStart, self.TxtFerruleEnd, self.TxtFerruleSpacing, self.TxtPropParam, self.TxtBracingQty, self.TxtBracingDist, self.TxtBracingHeight]
        for tb in tbs: tb.TextChanged += self.trigger_preview
        cbs = [self.ChkGrout, self.ChkVoid, self.ChkTopLifter, self.ChkEdgeLifter, self.ChkFerrule, self.ChkBracing,
               self.ChkGroutEqual, self.ChkVoidEqual, self.ChkTopLifterCustom, self.ChkEdgeLifterCustom, self.ChkBracingCustom, self.ChkBracingHeightCustom]
        for cb in cbs: cb.Click += self.trigger_preview
        self.CmbHostFace.SelectionChanged += self.trigger_preview
        self.CmbEdgePosition.SelectionChanged += self.trigger_preview

    def on_window_loaded(self, sender, args): self.draw_preview()
    def on_canvas_size_changed(self, sender, args): self.draw_preview()
    def trigger_preview(self, sender, args): self.draw_preview()

    def draw_preview(self):
        c = self.PreviewCanvas
        if c.ActualWidth == 0: return
        c.Children.Clear()
        self.LblPreviewError.Visibility = System.Windows.Visibility.Hidden
        try:
            do_grout = self.ChkGrout.IsChecked
            do_void = self.ChkVoid.IsChecked
            do_top = self.ChkTopLifter.IsChecked
            do_edge = self.ChkEdgeLifter.IsChecked
            do_ferrule = self.ChkFerrule.IsChecked
            do_bracing = self.ChkBracing.IsChecked
            
            do_grout_eq = self.ChkGroutEqual.IsChecked
            do_void_eq = self.ChkVoidEqual.IsChecked
            grout_edge_l = float(self.TxtGroutEdgeL.Text) if self.TxtGroutEdgeL.Text else 150
            grout_edge_r = float(self.TxtGroutEdgeR.Text) if self.TxtGroutEdgeR.Text else 150
            void_edge_l = float(self.TxtVoidEdgeL.Text) if self.TxtVoidEdgeL.Text else 150
            void_edge_r = float(self.TxtVoidEdgeR.Text) if self.TxtVoidEdgeR.Text else 150
            
            grout_qty = int(self.TxtGroutQty.Text) if self.TxtGroutQty.Text else 0
            grout_spacing = float(self.TxtGroutSpacing.Text) if self.TxtGroutSpacing.Text else 0
            void_qty = int(self.TxtVoidQty.Text) if self.TxtVoidQty.Text else 0
            void_spacing = float(self.TxtVoidSpacing.Text) if self.TxtVoidSpacing.Text else 0
            
            f_start = float(self.TxtFerruleStart.Text) if self.TxtFerruleStart.Text else 0
            f_end = float(self.TxtFerruleEnd.Text) if self.TxtFerruleEnd.Text else 0
            f_spacing = float(self.TxtFerruleSpacing.Text) if self.TxtFerruleSpacing.Text else 0
            
            pad_x = 80; pad_y = 100
            cw = c.ActualWidth; ch = c.ActualHeight
            draw_w = cw - 2*pad_x; draw_h = ch - 2*pad_y
            if draw_w <= 0 or draw_h <= 0: return
            
            scale = min(draw_w / self.wall_L_mm, draw_h / self.wall_H_mm)
            rect_w = self.wall_L_mm * scale; rect_h = self.wall_H_mm * scale
            off_x = pad_x + (draw_w - rect_w)/2.0; off_y = pad_y + (draw_h - rect_h)/2.0
            
            def pt(x_mm, z_mm): return off_x + x_mm * scale, off_y + rect_h - z_mm * scale
                
            def draw_dim_h(x_mm_start, x_mm_end, y_px_val, text, brush=Brushes.DimGray):
                px_s, _ = pt(x_mm_start, 0); px_e, _ = pt(x_mm_end, 0)
                l = Line(); l.X1=px_s; l.Y1=y_px_val; l.X2=px_e; l.Y2=y_px_val; l.Stroke=brush; l.StrokeThickness=1
                t1 = Line(); t1.X1=px_s; t1.Y1=y_px_val-4; t1.X2=px_s; t1.Y2=y_px_val+4; t1.Stroke=brush; t1.StrokeThickness=1
                t2 = Line(); t2.X1=px_e; t2.Y1=y_px_val-4; t2.X2=px_e; t2.Y2=y_px_val+4; t2.Stroke=brush; t2.StrokeThickness=1
                c.Children.Add(l); c.Children.Add(t1); c.Children.Add(t2)
                txt = TextBlock(); txt.Text = text; txt.Foreground = brush; txt.FontSize = 10
                Canvas.SetLeft(txt, (px_s+px_e)/2.0 - len(text)*3)
                Canvas.SetTop(txt, y_px_val - 15)
                c.Children.Add(txt)

            def draw_dim_v(x_px_val, z_mm_start, z_mm_end, text, brush=Brushes.DimGray):
                _, px_s = pt(0, z_mm_start); _, px_e = pt(0, z_mm_end)
                l = Line(); l.X1=x_px_val; l.Y1=px_s; l.X2=x_px_val; l.Y2=px_e; l.Stroke=brush; l.StrokeThickness=1
                t1 = Line(); t1.X1=x_px_val-4; t1.Y1=px_s; t1.X2=x_px_val+4; t1.Y2=px_s; t1.Stroke=brush; t1.StrokeThickness=1
                t2 = Line(); t2.X1=x_px_val-4; t2.Y1=px_e; t2.X2=x_px_val+4; t2.Y2=px_e; t2.Stroke=brush; t2.StrokeThickness=1
                c.Children.Add(l); c.Children.Add(t1); c.Children.Add(t2)
                txt = TextBlock(); txt.Text = text; txt.Foreground = brush; txt.FontSize = 10
                Canvas.SetLeft(txt, x_px_val + 5)
                Canvas.SetTop(txt, (px_s+px_e)/2.0 - 7)
                c.Children.Add(txt)
                
            def draw_dim_string_h(pts, y_px_val, brush=Brushes.DimGray):
                for i in range(len(pts)-1):
                    x_start = pts[i]
                    x_end = pts[i+1]
                    dist = x_end - x_start
                    if dist > 0.1: draw_dim_h(x_start, x_end, y_px_val, str(int(round(dist))), brush)
                    
            def draw_dim_string_v(pts, x_px_val, brush=Brushes.DimGray):
                for i in range(len(pts)-1):
                    z_start = pts[i]
                    z_end = pts[i+1]
                    dist = z_end - z_start
                    if dist > 0.1: draw_dim_v(x_px_val, z_start, z_end, str(int(round(dist))), brush)

            def get_clean_pts(raw_pts):
                final_pts = []
                for p in sorted(raw_pts):
                    if not final_pts or abs(p - final_pts[-1]) > 0.1:
                        final_pts.append(p)
                return final_pts

            def add_rect_custom(x_mm, z_mm, brush, w, h, pivot_x="center", pivot_y="center", shift_x=0, shift_y=0):
                cx, cy = pt(x_mm, z_mm)
                r = Rectangle(); r.Width = w; r.Height = h
                r.Fill = brush; r.Stroke = Brushes.Black; r.StrokeThickness = 1
                
                left = cx - w/2.0
                if pivot_x == "left": left = cx
                elif pivot_x == "right": left = cx - w
                
                top = cy - h/2.0
                if pivot_y == "bottom": top = cy - h
                elif pivot_y == "top": top = cy
                
                Canvas.SetLeft(r, left + shift_x)
                Canvas.SetTop(r, top + shift_y)
                c.Children.Add(r)
                
            # Draw Wall
            wall_r = Rectangle(); wall_r.Width = rect_w; wall_r.Height = rect_h
            wall_r.Fill = Brushes.LightGray; wall_r.Stroke = Brushes.Black; wall_r.StrokeThickness = 2
            Canvas.SetLeft(wall_r, off_x); Canvas.SetTop(wall_r, off_y)
            c.Children.Add(wall_r)
            
            # Draw Center of Gravity (CG)
            cg_x = self.wall_L_mm / 2.0
            cg_z = self.wall_H_mm / 2.0
            cx, cy = pt(cg_x, cg_z)
            
            r_cg = 8
            cg_el = Ellipse()
            cg_el.Width = r_cg * 2
            cg_el.Height = r_cg * 2
            cg_el.Stroke = Brushes.Black
            cg_el.StrokeThickness = 1
            Canvas.SetLeft(cg_el, cx - r_cg)
            Canvas.SetTop(cg_el, cy - r_cg)
            c.Children.Add(cg_el)
            
            l_h = Line(); l_h.X1 = cx - r_cg - 4; l_h.Y1 = cy; l_h.X2 = cx + r_cg + 4; l_h.Y2 = cy
            l_h.Stroke = Brushes.Black; l_h.StrokeThickness = 1
            l_v = Line(); l_v.X1 = cx; l_v.Y1 = cy - r_cg - 4; l_v.X2 = cx; l_v.Y2 = cy + r_cg + 4
            l_v.Stroke = Brushes.Black; l_v.StrokeThickness = 1
            c.Children.Add(l_h)
            c.Children.Add(l_v)
            
            txt_g = TextBlock()
            txt_g.Text = "CG"
            txt_g.Foreground = Brushes.Black
            txt_g.FontSize = 10
            txt_g.FontWeight = System.Windows.FontWeights.Bold
            Canvas.SetLeft(txt_g, cx + r_cg + 4)
            Canvas.SetTop(txt_g, cy - 10)
            c.Children.Add(txt_g)
            
            # Pre-calculate common metrics
            edge_pos = self.CmbEdgePosition.SelectedIndex
            
            if self.ChkBracingHeightCustom.IsChecked:
                z_brace = float(self.TxtBracingHeight.Text) if self.TxtBracingHeight.Text else 1500
            else:
                z_brace = round_up_to_multiple(self.wall_H_mm * 3.0/5.0, 100)
                
            if self.ChkBracingCustom.IsChecked:
                brace_qty = int(self.TxtBracingQty.Text) if self.TxtBracingQty.Text else 2
                brace_space = float(self.TxtBracingDist.Text) if self.TxtBracingDist.Text else 0
            else:
                brace_qty = 2
                brace_space = round_up_to_multiple(self.wall_L_mm / 4.0, 100)
                
            brace_offsets = []
            half_b = brace_qty // 2
            for i in range(1, half_b + 1):
                brace_offsets.append(i * brace_space)
                brace_offsets.append(-i * brace_space)
            if brace_qty % 2 != 0:
                brace_offsets.append(0)
            brace_x_positions = [self.wall_L_mm / 2.0 + off for off in brace_offsets]
            
            if self.ChkTopLifterCustom.IsChecked:
                top_qty = int(self.TxtTopLifterQty.Text) if self.TxtTopLifterQty.Text else 2
                top_space = float(self.TxtTopLifterDist.Text) if self.TxtTopLifterDist.Text else 0
            else:
                top_qty = 2
                top_space = round_up_to_multiple(self.wall_L_mm / 4.0, 100)
                
            top_offsets = []
            half_q = top_qty // 2
            for i in range(1, half_q + 1):
                top_offsets.append(i * top_space)
                top_offsets.append(-i * top_space)
            if top_qty % 2 != 0:
                top_offsets.append(0)
            top_x_positions = [self.wall_L_mm / 2.0 + off for off in top_offsets]
            
            if self.ChkEdgeLifterCustom.IsChecked:
                edge_qty = int(self.TxtEdgeLifterQty.Text) if self.TxtEdgeLifterQty.Text else 2
                edge_space = float(self.TxtEdgeLifterDist.Text) if self.TxtEdgeLifterDist.Text else 0
            else:
                edge_qty = 2
                edge_space = round_down_to_multiple(self.wall_H_mm / 4.0, 100)
                
            edge_offsets = []
            half_e = edge_qty // 2
            for i in range(1, half_e + 1):
                edge_offsets.append(i * edge_space)
                edge_offsets.append(-i * edge_space)
            if edge_qty % 2 != 0:
                edge_offsets.append(0)
            edge_z_positions = [self.wall_H_mm / 2.0 + off for off in edge_offsets]
            
            # Prepare Ferrule points for dims and drawing
            pts_x = [f_start]
            curr = f_start
            while curr + f_spacing + f_end <= self.wall_L_mm + 0.1:
                curr += f_spacing
                pts_x.append(curr)
            if pts_x[-1] < self.wall_L_mm - f_end - 0.1:
                pts_x.append(self.wall_L_mm - f_end)
            
            # --- DRAW DIMS STRINGS ---
            # TOP DIMS
            if do_void and void_qty > 0:
                if do_void_eq:
                    if void_qty > 1:
                        void_spacing = (self.wall_L_mm - void_edge_l - void_edge_r) / (void_qty - 1)
                        v_start_off = void_edge_l
                    else:
                        void_spacing = 0
                        v_start_off = void_edge_l + (self.wall_L_mm - void_edge_l - void_edge_r) / 2.0
                else:
                    v_start_off = (self.wall_L_mm - (void_spacing * (void_qty - 1))) / 2.0
                pts = get_clean_pts([0] + [v_start_off + i * void_spacing for i in range(void_qty)] + [self.wall_L_mm])
                draw_dim_string_h(pts, off_y - 20, Brushes.Blue)
            if do_top:
                pts = get_clean_pts([0] + top_x_positions + [self.wall_L_mm])
                draw_dim_string_h(pts, off_y - 45, Brushes.DarkGoldenrod)
            draw_dim_string_h([0, self.wall_L_mm], off_y - 70)
            
            # RIGHT DIMS
            if do_edge and edge_pos in [1, 2]: # Right or Both
                pts = get_clean_pts([0] + edge_z_positions + [self.wall_H_mm])
                draw_dim_string_v(pts, off_x + rect_w + 20, Brushes.DarkGreen)
            draw_dim_string_v([0, self.wall_H_mm], off_x + rect_w + 45)
            
            # LEFT DIMS
            if do_bracing:
                pts = get_clean_pts([0, z_brace, self.wall_H_mm])
                draw_dim_string_v(pts, off_x - 20, Brushes.Purple)
            if do_edge and edge_pos in [0, 2]: # Left or Both
                pts = get_clean_pts([0] + edge_z_positions + [self.wall_H_mm])
                draw_dim_string_v(pts, off_x - 45, Brushes.DarkGreen)
                
            # BOTTOM DIMS (Grout)
            if do_grout and grout_qty > 0:
                if do_grout_eq:
                    if grout_qty > 1:
                        grout_spacing = (self.wall_L_mm - grout_edge_l - grout_edge_r) / (grout_qty - 1)
                        g_start_off = grout_edge_l
                    else:
                        grout_spacing = 0
                        g_start_off = grout_edge_l + (self.wall_L_mm - grout_edge_l - grout_edge_r) / 2.0
                else:
                    g_start_off = (self.wall_L_mm - (grout_spacing * (grout_qty - 1))) / 2.0
                pts = get_clean_pts([0] + [g_start_off + i * grout_spacing for i in range(grout_qty)] + [self.wall_L_mm])
                draw_dim_string_h(pts, off_y + rect_h + 20, Brushes.Red)
                
            # IN-WALL DIMS (Bracing & Ferrule)
            if do_bracing and len(brace_x_positions) > 0:
                pts = get_clean_pts([0] + brace_x_positions + [self.wall_L_mm])
                y_pos = off_y + rect_h - z_brace * scale + 25
                draw_dim_string_h(pts, y_pos, Brushes.Purple)
                    
            if do_ferrule and len(pts_x) > 0:
                pts = get_clean_pts([0] + pts_x + [self.wall_L_mm])
                y_pos = off_y + rect_h - self.recess_z_mm * scale + 25
                draw_dim_string_h(pts, y_pos, Brushes.Teal)
            
            # --- DRAW COMPONENTS ---
            if do_grout and grout_qty > 0:
                if do_grout_eq:
                    if grout_qty > 1:
                        grout_spacing = (self.wall_L_mm - grout_edge_l - grout_edge_r) / (grout_qty - 1)
                        g_start_off = grout_edge_l
                    else:
                        grout_spacing = 0
                        g_start_off = grout_edge_l + (self.wall_L_mm - grout_edge_l - grout_edge_r) / 2.0
                else:
                    g_start_off = (self.wall_L_mm - (grout_spacing * (grout_qty - 1))) / 2.0
                for i in range(grout_qty):
                    x = g_start_off + i * grout_spacing
                    add_rect_custom(x, 0, Brushes.Red, w=8, h=50, pivot_y="bottom", shift_y=-2)
                    
            if do_void and void_qty > 0:
                if do_void_eq:
                    if void_qty > 1:
                        void_spacing = (self.wall_L_mm - void_edge_l - void_edge_r) / (void_qty - 1)
                        v_start_off = void_edge_l
                    else:
                        void_spacing = 0
                        v_start_off = void_edge_l + (self.wall_L_mm - void_edge_l - void_edge_r) / 2.0
                else:
                    v_start_off = (self.wall_L_mm - (void_spacing * (void_qty - 1))) / 2.0
                for i in range(void_qty):
                    x = v_start_off + i * void_spacing
                    add_rect_custom(x, self.wall_H_mm, Brushes.Blue, w=8, h=50, pivot_y="top", shift_y=2)
            
            if do_top:
                for x in top_x_positions:
                    add_rect_custom(x, self.wall_H_mm, Brushes.DarkGoldenrod, w=16, h=16, pivot_y="top")
                    
            if do_edge:
                for z in edge_z_positions:
                    if edge_pos in [0, 2]: # Left or Both
                        add_rect_custom(0, z, Brushes.DarkGreen, w=16, h=16, pivot_x="left", shift_x=-16)
                    if edge_pos in [1, 2]: # Right or Both
                        add_rect_custom(self.wall_L_mm, z, Brushes.DarkGreen, w=16, h=16, pivot_x="right", shift_x=16)
                
            if do_ferrule:
                for x in pts_x: add_rect_custom(x, self.recess_z_mm, Brushes.Teal, w=8, h=30, pivot_y="bottom")
                    
            if do_bracing:
                for x in brace_x_positions:
                    add_rect_custom(x, z_brace, Brushes.Purple, w=16, h=16)
                    
        except Exception as e:
            self.LblPreviewError.Text = "Error drawing preview: " + str(e)
            self.LblPreviewError.Visibility = System.Windows.Visibility.Visible

    def load_families(self):
        symbols = DB.FilteredElementCollector(doc).OfClass(DB.FamilySymbol).ToElements()
        grout_list = []; void_list = []; top_lifter_list = []; edge_lifter_list = []; ferrule_list = []; bracing_list = []
        for fs in symbols:
            try:
                fam_name = getattr(fs, "FamilyName", None)
                if not fam_name:
                    p = fs.get_Parameter(DB.BuiltInParameter.SYMBOL_NAME_PARAM)
                    fam_name = p.AsString() if p else "Unknown"
                p = fs.get_Parameter(DB.BuiltInParameter.SYMBOL_NAME_PARAM)
                sym_name = p.AsString() if p else ""
                name_lower = (fam_name + " " + sym_name).lower()
                item = FamilyItem(fs, fam_name + " - " + sym_name)
                if "grout" in name_lower or "ong bom" in name_lower or u"\u1ed1ng b\u01a1m" in name_lower: grout_list.append(item)
                if "void" in name_lower and not ("circle" in name_lower or "dummy" in name_lower): void_list.append(item)
                if "lifter" in name_lower or "cau" in name_lower or u"c\u1ea9u" in name_lower:
                    top_lifter_list.append(item); edge_lifter_list.append(item)
                if "ferrule" in name_lower or "insert" in name_lower or "noi" in name_lower or u"n\u1ed1i" in name_lower: ferrule_list.append(item)
                if "bracing" in name_lower or "chong" in name_lower or u"ch\u1ed1ng" in name_lower: bracing_list.append(item)
            except: pass
        setup_cmb(self.CmbGrout, grout_list); setup_cmb(self.CmbVoid, void_list); setup_cmb(self.CmbTopLifter, top_lifter_list)
        setup_cmb(self.CmbEdgeLifter, edge_lifter_list); setup_cmb(self.CmbFerrule, ferrule_list); setup_cmb(self.CmbBracing, bracing_list)
        self.CmbEdgePosition.SelectedIndex = 0; self.CmbHostFace.SelectedIndex = 0

    def load_config(self):
        try:
            from ht_core import user_config
            cfg = user_config.load_config("Precast_Model", default_json_path=self.config_path)
        except Exception:
            cfg = {}
            if os.path.exists(self.config_path):
                try:
                    with codecs.open(self.config_path, 'r', 'utf-8') as f:
                        cfg = json.load(f)
                except Exception:
                    cfg = {}
        if cfg:
            try:
                restore_cmb(self.CmbGrout, cfg.get('grout_fs')); restore_cmb(self.CmbVoid, cfg.get('void_fs'))
                restore_cmb(self.CmbTopLifter, cfg.get('top_lifter_fs')); restore_cmb(self.CmbEdgeLifter, cfg.get('edge_lifter_fs'))
                restore_cmb(self.CmbFerrule, cfg.get('ferrule_fs')); restore_cmb(self.CmbBracing, cfg.get('bracing_fs'))
                
                self.ChkGrout.IsChecked = cfg.get('chk_grout', True); self.ChkVoid.IsChecked = cfg.get('chk_void', True)
                self.ChkTopLifter.IsChecked = cfg.get('chk_top_lifter', True); self.ChkEdgeLifter.IsChecked = cfg.get('chk_edge_lifter', True)
                self.ChkFerrule.IsChecked = cfg.get('chk_ferrule', True); self.ChkBracing.IsChecked = cfg.get('chk_bracing', True)
                
                self.ChkGroutEqual.IsChecked = cfg.get('chk_grout_equal', False); self.ChkVoidEqual.IsChecked = cfg.get('chk_void_equal', False)
                self.TxtGroutEdgeL.Text = cfg.get('grout_edge_l', '150'); self.TxtGroutEdgeR.Text = cfg.get('grout_edge_r', '150')
                self.TxtVoidEdgeL.Text = cfg.get('void_edge_l', '150'); self.TxtVoidEdgeR.Text = cfg.get('void_edge_r', '150')
                
                self.ChkTopLifterCustom.IsChecked = cfg.get('chk_top_custom', False)
                self.ChkEdgeLifterCustom.IsChecked = cfg.get('chk_edge_custom', False)
                self.TxtTopLifterDist.Text = cfg.get('top_custom_dist', '900')
                self.TxtEdgeLifterDist.Text = cfg.get('edge_custom_dist', '1200')
                self.TxtTopLifterQty.Text = cfg.get('top_custom_qty', '2')
                self.TxtEdgeLifterQty.Text = cfg.get('edge_custom_qty', '2')
                self.ChkBracingCustom.IsChecked = cfg.get('chk_brace_custom', False)
                self.ChkBracingHeightCustom.IsChecked = cfg.get('chk_brace_height_custom', False)
                self.TxtBracingQty.Text = cfg.get('brace_custom_qty', '2')
                self.TxtBracingDist.Text = cfg.get('brace_custom_dist', '900')
                self.TxtBracingHeight.Text = cfg.get('brace_custom_height', '1500')
                
                self.TxtGroutOffset.Text = cfg.get('grout_offset', '0'); self.TxtVoidOffset.Text = cfg.get('void_offset', '0')
                self.TxtTopLifterOffset.Text = cfg.get('top_lifter_offset', '0'); self.TxtEdgeLifterOffset.Text = cfg.get('edge_lifter_offset', '0')
                self.TxtFerruleOffset.Text = cfg.get('ferrule_offset', '0')
                self.TxtGroutQty.Text = cfg.get('grout_qty', '5'); self.TxtGroutSpacing.Text = cfg.get('grout_spacing', '600')
                self.TxtVoidQty.Text = cfg.get('void_qty', '5'); self.TxtVoidSpacing.Text = cfg.get('void_spacing', '600')
                self.TxtFerruleStart.Text = cfg.get('ferrule_start', '150'); self.TxtFerruleEnd.Text = cfg.get('ferrule_end', '150')
                self.TxtFerruleSpacing.Text = cfg.get('ferrule_spacing', '600'); self.TxtPropParam.Text = cfg.get('prop_param', 'Prop Height')
                if 'edge_pos' in cfg: self.CmbEdgePosition.SelectedIndex = cfg['edge_pos']
            except: pass

    def save_config(self):
        cfg = {
            'grout_fs': self.CmbGrout.SelectedItem.Name if self.CmbGrout.SelectedItem else None,
            'void_fs': self.CmbVoid.SelectedItem.Name if self.CmbVoid.SelectedItem else None,
            'top_lifter_fs': self.CmbTopLifter.SelectedItem.Name if self.CmbTopLifter.SelectedItem else None,
            'edge_lifter_fs': self.CmbEdgeLifter.SelectedItem.Name if self.CmbEdgeLifter.SelectedItem else None,
            'ferrule_fs': self.CmbFerrule.SelectedItem.Name if self.CmbFerrule.SelectedItem else None,
            'bracing_fs': self.CmbBracing.SelectedItem.Name if self.CmbBracing.SelectedItem else None,
            'chk_grout': self.ChkGrout.IsChecked, 'chk_void': self.ChkVoid.IsChecked, 'chk_top_lifter': self.ChkTopLifter.IsChecked,
            'chk_edge_lifter': self.ChkEdgeLifter.IsChecked, 'chk_ferrule': self.ChkFerrule.IsChecked, 'chk_bracing': self.ChkBracing.IsChecked,
            'chk_grout_equal': self.ChkGroutEqual.IsChecked, 'chk_void_equal': self.ChkVoidEqual.IsChecked,
            'grout_edge_l': self.TxtGroutEdgeL.Text, 'grout_edge_r': self.TxtGroutEdgeR.Text,
            'void_edge_l': self.TxtVoidEdgeL.Text, 'void_edge_r': self.TxtVoidEdgeR.Text,
            'chk_top_custom': self.ChkTopLifterCustom.IsChecked, 'chk_edge_custom': self.ChkEdgeLifterCustom.IsChecked,
            'top_custom_dist': self.TxtTopLifterDist.Text, 'edge_custom_dist': self.TxtEdgeLifterDist.Text,
            'top_custom_qty': self.TxtTopLifterQty.Text, 'edge_custom_qty': self.TxtEdgeLifterQty.Text,
            'chk_brace_custom': self.ChkBracingCustom.IsChecked, 'chk_brace_height_custom': self.ChkBracingHeightCustom.IsChecked,
            'brace_custom_qty': self.TxtBracingQty.Text, 'brace_custom_dist': self.TxtBracingDist.Text, 'brace_custom_height': self.TxtBracingHeight.Text,
            'grout_offset': self.TxtGroutOffset.Text, 'void_offset': self.TxtVoidOffset.Text, 'top_lifter_offset': self.TxtTopLifterOffset.Text,
            'edge_lifter_offset': self.TxtEdgeLifterOffset.Text, 'ferrule_offset': self.TxtFerruleOffset.Text,
            'grout_qty': self.TxtGroutQty.Text, 'grout_spacing': self.TxtGroutSpacing.Text,
            'void_qty': self.TxtVoidQty.Text, 'void_spacing': self.TxtVoidSpacing.Text, 
            'ferrule_start': self.TxtFerruleStart.Text,
            'ferrule_end': self.TxtFerruleEnd.Text, 'ferrule_spacing': self.TxtFerruleSpacing.Text, 'prop_param': self.TxtPropParam.Text,
            'edge_pos': self.CmbEdgePosition.SelectedIndex
        }
        try:
            from ht_core import user_config
            user_config.save_config("Precast_Model", cfg)
        except Exception:
            pass

    def _place_bracings_on_wall(self, wall, fs_bracing, prop_param_name="Prop Height"):
        if not fs_bracing.IsActive:
            fs_bracing.Activate()
            doc.Regenerate()
        int_refs = DB.HostObjectUtils.GetSideFaces(wall, DB.ShellLayerType.Interior)
        if not int_refs: return 0
        face_ref  = int_refs[0]
        wall_face = wall.GetGeometryObjectFromReference(face_ref)
        if not isinstance(wall_face, DB.PlanarFace): return 0
        face_normal = wall_face.FaceNormal
        face_origin = wall_face.Origin
        loc_curve  = wall.Location.Curve
        wall_start = loc_curve.GetEndPoint(0); wall_end = loc_curve.GetEndPoint(1)
        direction  = (wall_end - wall_start).Normalize()
        L_ft       = (wall_end - wall_start).GetLength()
        h_param = wall.get_Parameter(DB.BuiltInParameter.WALL_USER_HEIGHT_PARAM)
        if not h_param: return 0
        H_ft = h_param.AsDouble()
        H_mm = H_ft * 304.8; L_mm = L_ft * 304.8
        wall_bbox = wall.get_BoundingBox(None)
        base_z = wall_bbox.Min.Z if wall_bbox else wall_start.Z
        
        if self.ChkBracingHeightCustom.IsChecked:
            bracing_z_mm = float(self.TxtBracingHeight.Text) if self.TxtBracingHeight.Text else 1500
        else:
            bracing_z_mm = round_up_to_multiple(H_mm * 3.0 / 5.0, 100)
            
        bracing_z_ft = base_z + mm_to_ft(bracing_z_mm)
        prop_height_ft = mm_to_ft(bracing_z_mm)

        if self.ChkBracingCustom.IsChecked:
            brace_qty = int(self.TxtBracingQty.Text) if self.TxtBracingQty.Text else 2
            brace_space = float(self.TxtBracingDist.Text) if self.TxtBracingDist.Text else 0
        else:
            brace_qty = 2
            brace_space = round_up_to_multiple(L_mm / 4.0, 100)

        t_positions = []
        half_b = brace_qty // 2
        center_ft = L_ft / 2.0
        for i in range(1, half_b + 1):
            off_ft = mm_to_ft(i * brace_space)
            t_positions.append(center_ft + off_ft)
            t_positions.append(center_ft - off_ft)
        if brace_qty % 2 != 0:
            t_positions.append(center_ft)
        for t in t_positions:
            raw_pt = wall_start + direction.Multiply(t)
            pt_with_z = DB.XYZ(raw_pt.X, raw_pt.Y, bracing_z_ft)
            dist = (pt_with_z - face_origin).DotProduct(face_normal)
            place_pt = pt_with_z - face_normal.Multiply(dist)
            inst = doc.Create.NewFamilyInstance(face_ref, place_pt, DB.XYZ(0, 0, 1), fs_bracing)
            if inst and prop_param_name:
                param = inst.LookupParameter(prop_param_name)
                if param and not param.IsReadOnly: param.Set(prop_height_ft)
        return len(t_positions)

    def execute_transaction(self):
        self.save_config()
        do_grout = self.ChkGrout.IsChecked; do_void = self.ChkVoid.IsChecked; do_top_lifter = self.ChkTopLifter.IsChecked
        do_edge_lifter = self.ChkEdgeLifter.IsChecked; do_ferrule = self.ChkFerrule.IsChecked; do_bracing = self.ChkBracing.IsChecked
        do_grout_eq = self.ChkGroutEqual.IsChecked; do_void_eq = self.ChkVoidEqual.IsChecked
        grout_item = self.CmbGrout.SelectedItem; void_item = self.CmbVoid.SelectedItem; top_lifter_item = self.CmbTopLifter.SelectedItem
        edge_lifter_item = self.CmbEdgeLifter.SelectedItem; ferrule_item = self.CmbFerrule.SelectedItem; bracing_item = self.CmbBracing.SelectedItem
        prop_param_name = self.TxtPropParam.Text.strip() if do_bracing else "" 
        try:
            grout_qty = int(self.TxtGroutQty.Text)
            grout_spacing_ft = mm_to_ft(float(self.TxtGroutSpacing.Text))
            grout_edge_l_ft = mm_to_ft(float(self.TxtGroutEdgeL.Text) if self.TxtGroutEdgeL.Text else 150.0)
            grout_edge_r_ft = mm_to_ft(float(self.TxtGroutEdgeR.Text) if self.TxtGroutEdgeR.Text else 150.0)
            void_qty = int(self.TxtVoidQty.Text)
            void_spacing_ft = mm_to_ft(float(self.TxtVoidSpacing.Text))
            void_edge_l_ft = mm_to_ft(float(self.TxtVoidEdgeL.Text) if self.TxtVoidEdgeL.Text else 150.0)
            void_edge_r_ft = mm_to_ft(float(self.TxtVoidEdgeR.Text) if self.TxtVoidEdgeR.Text else 150.0)
            
            offset_grout_ft = mm_to_ft(float(self.TxtGroutOffset.Text))
            offset_void_ft = mm_to_ft(float(self.TxtVoidOffset.Text))
            offset_top_lifter_ft = mm_to_ft(float(self.TxtTopLifterOffset.Text))
            offset_edge_lifter_ft = mm_to_ft(float(self.TxtEdgeLifterOffset.Text))
            offset_ferrule_ft = mm_to_ft(float(self.TxtFerruleOffset.Text))
            f_start = float(self.TxtFerruleStart.Text); f_end = float(self.TxtFerruleEnd.Text); f_spacing = float(self.TxtFerruleSpacing.Text)
            host_mode = self.CmbHostFace.SelectedIndex
            wall = self.target_wall
            recess_elem = self.target_recess
            t = DB.Transaction(doc, "Place Precast Details")
            t.Start()
            try:
                line = wall.Location.Curve
                p0 = line.GetEndPoint(0); p1 = line.GetEndPoint(1)
                dir = (p1 - p0).Normalize()
                length = line.Length
                bbox = wall.get_BoundingBox(None)
                bottom_z = bbox.Min.Z; top_z = bbox.Max.Z
                wall_width_ft = wall.Width
                half_width_ft = wall_width_ft / 2.0
                ref_face = None
                
                ref_dir_up = DB.XYZ(0,0,1) if host_mode == 0 else dir
                ref_dir_down = DB.XYZ(0,0,-1) if host_mode == 0 else dir

                if host_mode == 0:
                    ref_face = DB.HostObjectUtils.GetSideFaces(wall, DB.ShellLayerType.Interior)[0]
                else:
                    geom_elem = wall.get_Geometry(DB.Options())
                    main_solid = None
                    if geom_elem:
                        for g in geom_elem:
                            if isinstance(g, DB.Solid) and g.Volume > 0:
                                main_solid = g
                                break
                    if main_solid:
                        exterior_face_ref = DB.HostObjectUtils.GetSideFaces(wall, DB.ShellLayerType.Interior)[0]
                        exterior_face = doc.GetElement(exterior_face_ref.ElementId).GetGeometryObjectFromReference(exterior_face_ref)
                        if exterior_face:
                            normal = exterior_face.FaceNormal
                            up_dir = DB.XYZ(0,0,1)
                            edge_dir = normal.CrossProduct(up_dir)
                            match_face = get_largest_face(main_solid, edge_dir)
                            if match_face: ref_face = match_face.Reference

                if ref_face:
                    face_normal = None; face_origin = None
                    try:
                        face_obj = wall.GetGeometryObjectFromReference(ref_face)
                        if isinstance(face_obj, DB.PlanarFace):
                            face_normal = face_obj.FaceNormal
                            face_origin = face_obj.Origin
                    except: pass
                    
                    for f in [grout_item, void_item, top_lifter_item, edge_lifter_item, ferrule_item, bracing_item]:
                        if f and not f.fs.IsActive: f.fs.Activate()
                        
                    if do_grout and grout_item and grout_qty > 0:
                        if do_grout_eq:
                            if grout_qty > 1:
                                curr_spacing_ft = (length - grout_edge_l_ft - grout_edge_r_ft) / (grout_qty - 1)
                                start_offset = grout_edge_l_ft
                            else:
                                curr_spacing_ft = 0
                                start_offset = grout_edge_l_ft + (length - grout_edge_l_ft - grout_edge_r_ft) / 2.0
                        else:
                            curr_spacing_ft = grout_spacing_ft
                            start_offset = (length - (curr_spacing_ft * (grout_qty - 1))) / 2.0
                            
                        for i in range(grout_qty):
                            curr_dist = start_offset + i * curr_spacing_ft
                            raw_pt = p0 + dir * curr_dist
                            pt_with_z = DB.XYZ(raw_pt.X, raw_pt.Y, bottom_z + offset_grout_ft)
                            place_pt = project_pt_on_face(pt_with_z, face_normal, face_origin)
                            inst = doc.Create.NewFamilyInstance(ref_face, place_pt, ref_dir_up, grout_item.fs)
                            set_x_dimension(inst, half_width_ft)
                            
                    if do_void and void_item and void_qty > 0:
                        if do_void_eq:
                            if void_qty > 1:
                                curr_spacing_ft = (length - void_edge_l_ft - void_edge_r_ft) / (void_qty - 1)
                                start_offset = void_edge_l_ft
                            else:
                                curr_spacing_ft = 0
                                start_offset = void_edge_l_ft + (length - void_edge_l_ft - void_edge_r_ft) / 2.0
                        else:
                            curr_spacing_ft = void_spacing_ft
                            start_offset = (length - (curr_spacing_ft * (void_qty - 1))) / 2.0
                            
                        for i in range(void_qty):
                            curr_dist = start_offset + i * curr_spacing_ft
                            raw_pt = p0 + dir * curr_dist
                            pt_with_z = DB.XYZ(raw_pt.X, raw_pt.Y, top_z + offset_void_ft)
                            place_pt = project_pt_on_face(pt_with_z, face_normal, face_origin)
                            inst = doc.Create.NewFamilyInstance(ref_face, place_pt, ref_dir_down, void_item.fs)
                            set_x_dimension(inst, half_width_ft)
                                
                    if do_top_lifter and top_lifter_item:
                        if self.ChkTopLifterCustom.IsChecked:
                            top_qty = int(self.TxtTopLifterQty.Text) if self.TxtTopLifterQty.Text else 2
                            top_space = float(self.TxtTopLifterDist.Text) if self.TxtTopLifterDist.Text else 0
                        else:
                            top_qty = 2
                            length_mm = length * 304.8
                            top_space = round_up_to_multiple(length_mm / 4.0, 100)
                            
                        half_q = top_qty // 2
                        for i in range(1, half_q + 1):
                            offset_ft = mm_to_ft(i * top_space)
                            pt_l = p0 + dir * (length / 2.0 - offset_ft)
                            pt_r = p0 + dir * (length / 2.0 + offset_ft)
                            pl_l = project_pt_on_face(DB.XYZ(pt_l.X, pt_l.Y, top_z + offset_top_lifter_ft), face_normal, face_origin)
                            pl_r = project_pt_on_face(DB.XYZ(pt_r.X, pt_r.Y, top_z + offset_top_lifter_ft), face_normal, face_origin)
                            inst1 = doc.Create.NewFamilyInstance(ref_face, pl_l, ref_dir_down, top_lifter_item.fs)
                            set_x_dimension(inst1, half_width_ft)
                            inst2 = doc.Create.NewFamilyInstance(ref_face, pl_r, ref_dir_down, top_lifter_item.fs)
                            set_x_dimension(inst2, half_width_ft)
                        
                        if top_qty % 2 != 0:
                            pt_c = p0 + dir * (length / 2.0)
                            pl_c = project_pt_on_face(DB.XYZ(pt_c.X, pt_c.Y, top_z + offset_top_lifter_ft), face_normal, face_origin)
                            inst_c = doc.Create.NewFamilyInstance(ref_face, pl_c, ref_dir_down, top_lifter_item.fs)
                            set_x_dimension(inst_c, half_width_ft)

                    if do_edge_lifter and edge_lifter_item:
                        edge_pos_mode = self.CmbEdgePosition.SelectedIndex
                        if self.ChkEdgeLifterCustom.IsChecked:
                            edge_qty = int(self.TxtEdgeLifterQty.Text) if self.TxtEdgeLifterQty.Text else 2
                            edge_space = float(self.TxtEdgeLifterDist.Text) if self.TxtEdgeLifterDist.Text else 0
                        else:
                            edge_qty = 2
                            height_mm = (top_z - bottom_z) * 304.8
                            edge_space = round_down_to_multiple(height_mm / 4.0, 100)
                            
                        centroid_z = bottom_z + (top_z - bottom_z) / 2.0
                        
                        def place_edge_single(target_z):
                            if edge_pos_mode in [0, 2]: # Left
                                rdir = dir if host_mode == 0 else dir
                                pt = DB.XYZ(p0.X, p0.Y, target_z) + dir * offset_edge_lifter_ft
                                pl = project_pt_on_face(pt, face_normal, face_origin)
                                i1 = doc.Create.NewFamilyInstance(ref_face, pl, rdir, edge_lifter_item.fs)
                                set_x_dimension(i1, half_width_ft)
                            if edge_pos_mode in [1, 2]: # Right
                                rdir = -dir if host_mode == 0 else dir
                                pt = DB.XYZ(p1.X, p1.Y, target_z) - dir * offset_edge_lifter_ft
                                pl = project_pt_on_face(pt, face_normal, face_origin)
                                i1 = doc.Create.NewFamilyInstance(ref_face, pl, rdir, edge_lifter_item.fs)
                                set_x_dimension(i1, half_width_ft)
                                
                        half_e = edge_qty // 2
                        for i in range(1, half_e + 1):
                            offset_z_ft = mm_to_ft(i * edge_space)
                            place_edge_single(centroid_z + offset_z_ft)
                            place_edge_single(centroid_z - offset_z_ft)
                            
                        if edge_qty % 2 != 0:
                            place_edge_single(centroid_z)
                        
                    if do_ferrule and recess_elem:
                        _, _, _, recess_z = get_recess_data_from_bbox(recess_elem, dir)
                        if recess_z is not None:
                            raw_pts = compute_ferrule_positions(0.0, length, p0, dir, f_start, f_end, f_spacing)
                            for pt in raw_pts:
                                pt_with_z = DB.XYZ(pt.X, pt.Y, recess_z + offset_ferrule_ft)
                                place_pt = project_pt_on_face(pt_with_z, face_normal, face_origin)
                                doc.Create.NewFamilyInstance(ref_face, place_pt, ref_dir_up, ferrule_item.fs)

                    if do_bracing and bracing_item:
                        self._place_bracings_on_wall(wall, bracing_item.fs, prop_param_name)
                t.Commit()
                return True
            except Exception as ex:
                t.RollBack()
                forms.alert(u"Error on wall:\n" + str(ex) + u"\n" + traceback.format_exc())
                return False
        except Exception as ex:
            forms.alert(u"Lỗi nhập số liệu:\n" + str(ex))
            return False

    def btn_run_click(self, sender, e):
        if self.execute_transaction():
            self.continue_running = False
            self.Close()

    def btn_run_next_click(self, sender, e):
        if self.execute_transaction():
            self.continue_running = True
            self.Close()

    def btn_close_click(self, sender, e):
        self.save_config(); self.Close()

while True:
    try:
        r_wall = uidoc.Selection.PickObject(UI.Selection.ObjectType.Element, WallCurveSelectionFilter(), "Select Wall for Precast Detailing (Press ESC to exit)")
        target_wall = doc.GetElement(r_wall.ElementId)
    except:
        break # Exit loop when ESC is pressed

    if not target_wall or not isinstance(target_wall.Location, DB.LocationCurve):
        forms.alert(
            u"Đối tượng bạn chọn không có đường tim (LocationCurve) — ví dụ Cột hoặc Family dạng điểm.\n"
            u"Vui lòng chọn lại tấm Tường (Wall).",
            title=u"Precast Model"
        )
        continue

    try:
        r_recess = uidoc.Selection.PickObject(UI.Selection.ObjectType.Element, MySelectionFilter(), "Select Recess (Press ESC to skip if no Ferrules)")
        target_recess = doc.GetElement(r_recess.ElementId)
    except:
        target_recess = None

    window = PrecastModelWindow('ui.xaml', target_wall, target_recess)
    window.ShowDialog()
    
    if not window.continue_running:
        break