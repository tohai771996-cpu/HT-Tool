# -*- coding: utf-8 -*-
import System

def get_excel_app():
    try:
        import clr
        clr.AddReference("Microsoft.Office.Interop.Excel")
        from Microsoft.Office.Interop import Excel
        return Excel.ApplicationClass()
    except:
        excel_type = System.Type.GetTypeFromProgID("Excel.Application")
        return System.Activator.CreateInstance(excel_type)
