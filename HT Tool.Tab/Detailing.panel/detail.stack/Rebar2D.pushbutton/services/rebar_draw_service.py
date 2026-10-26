# -*- coding: utf-8 -*-
import math
from Autodesk.Revit.DB import (
    Transaction, FilteredElementCollector, GraphicsStyle,
    Line, XYZ
)
from System.Collections.Generic import List
from Autodesk.Revit.DB import ElementId

class RebarDrawService(object):
    def __init__(self, uidoc):
        self.uidoc = uidoc
        self.doc = uidoc.Document

    def get_line_styles(self):
        line_styles = FilteredElementCollector(self.doc) \
            .OfClass(GraphicsStyle) \
            .ToElements()
            
        valid_styles = []
        for gs in line_styles:
            if gs.GraphicsStyleCategory and gs.GraphicsStyleCategory.Parent:
                if gs.GraphicsStyleCategory.Parent.Name == "Lines":
                    valid_styles.append(gs)
        
        return sorted(valid_styles, key=lambda x: x.Name)

    def draw_shape(self, shape_id, dim_a, dim_b, dim_c, dim_r, line_style, insertion_pt):
        def mm_to_ft(mm):
            return mm / 304.8

        a = mm_to_ft(dim_a)
        b = mm_to_ft(dim_b)
        c = mm_to_ft(dim_c)
        r = mm_to_ft(dim_r)
        pt = insertion_pt
        
        view = self.doc.ActiveView
        right = view.RightDirection
        up = view.UpDirection
        
        points = []
        
        if shape_id == 0:
            # Straight (Shape 00)
            points = [pt, pt + right * a]
            
        elif shape_id == 1:
            # L-Shape (Shape 11)
            points = [pt + up * b, pt, pt + right * a]
            
        elif shape_id == 2:
            # U-Shape (Shape 21)
            points = [pt + up * a, pt, pt + right * b, pt + right * b + up * c]
            
        elif shape_id == 3:
            # Rectangular Stirrup
            p1 = pt
            p2 = pt + right * a
            p3 = p2 + up * b
            p4 = pt + up * b
            
            hook_len = mm_to_ft(100)
            # Standard 135 deg hooks
            vec_h1 = (right - up).Normalize()
            h1 = p4 + vec_h1 * hook_len
            
            vec_h2 = (right*0.5 - up).Normalize()
            h2 = p4 + vec_h2 * hook_len
            
            # Stirrup path: h1 -> p4 -> p1 -> p2 -> p3 -> p4 -> h2
            points = [h1, p4, p1, p2, p3, p4, h2]

        elif shape_id == 4:
            # Z-Shape (Vai bò / Crank)
            points = [pt + up * a, pt, pt + right * b, pt + right * b - up * c]

        def make_fillet(p1, p2, p3, rad):
            v1 = (p1 - p2).Normalize()
            v2 = (p3 - p2).Normalize()
            
            dot = v1.DotProduct(v2)
            dot = max(min(dot, 1.0), -1.0)
            theta = math.acos(dot)
            
            if theta < 0.01 or theta > math.pi - 0.01:
                return None, p2, p2
                
            d = rad / math.tan(theta / 2.0)
            # If the segment is too short for the radius, reduce the radius for this corner
            len1 = p1.DistanceTo(p2)
            len2 = p3.DistanceTo(p2)
            if d > len1 or d > len2:
                d = min(len1, len2) * 0.99
                rad = d * math.tan(theta / 2.0)
                
            pt_start = p2 + v1 * d
            pt_end = p2 + v2 * d
            
            v_bisect = (v1 + v2).Normalize()
            d_c = rad / math.sin(theta / 2.0)
            center = p2 + v_bisect * d_c
            
            pt_on_arc = center - v_bisect * rad
            
            from Autodesk.Revit.DB import Arc
            return Arc.Create(pt_start, pt_end, pt_on_arc), pt_start, pt_end

        curves = []
        if len(points) == 2 or r <= 0:
            for i in range(len(points)-1):
                curves.append(Line.CreateBound(points[i], points[i+1]))
        elif len(points) > 2:
            current_start = points[0]
            for i in range(1, len(points) - 1):
                p1_cur = points[i-1]
                p2_cur = points[i]
                p3_cur = points[i+1]
                
                arc, f_start, f_end = make_fillet(p1_cur, p2_cur, p3_cur, r)
                
                if arc:
                    if current_start.DistanceTo(f_start) > 0.004:
                        curves.append(Line.CreateBound(current_start, f_start))
                    curves.append(arc)
                    current_start = f_end
            
            last_pt = points[-1]
            if current_start.DistanceTo(last_pt) > 0.004:
                curves.append(Line.CreateBound(current_start, last_pt))

        with Transaction(self.doc, "Draw 2D Rebar Shape") as t:
            t.Start()
            for curve in curves:
                dc = self.doc.Create.NewDetailCurve(view, curve)
                if line_style:
                    dc.LineStyle = line_style
            t.Commit()
            
        return True
