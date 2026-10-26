import re

with open("script.py", "r", encoding="utf-8") as f:
    content = f.read()

# 1. Rename _on_cancel to _on_close
content = content.replace("def _on_cancel(self, sender, e):", "def _on_close(self, sender, e):")
content = content.replace("self.btnCancel.Click += self._on_cancel", "self.btnClose.Click += self._on_close")

# 2. Add btnScan to UI init
event_wire = "self.btnSelectAll.Click += self._on_select_all"
content = content.replace(event_wire, "self.btnScan.Click += self._on_scan\n        " + event_wire)

# 3. Add _on_scan handler
on_close = "def _on_close(self, sender, e):\n        self.Close()"
on_scan = "def _on_scan(self, sender, e):\n        global ext_handler\n        ext_handler.action = 'SCAN'\n        ext_event.Raise()"
content = content.replace(on_close, on_close + "\n\n    " + on_scan)

# 4. Update _on_run handler to use external event
on_run_end = """        self.spot_elev_top = bool(self.chkSpotElevTop.IsChecked)
        self.spot_elev_bottom = bool(self.chkSpotElevBottom.IsChecked)
        self.confirmed = True
        self.Close()"""
on_run_new = """        self.spot_elev_top = bool(self.chkSpotElevTop.IsChecked)
        self.spot_elev_bottom = bool(self.chkSpotElevBottom.IsChecked)
        self.confirmed = True
        
        global ext_handler
        ext_handler.action = 'RUN'
        ext_event.Raise()"""
content = content.replace(on_run_end, on_run_new)

# 5. Extract dimensioning logic from main
main_start = content.find("def main():")
dim_start = content.find("    # Save selection state and offsets")

if main_start != -1 and dim_start != -1:
    before_main = content[:main_start]
    dim_logic = content[dim_start:]
    
    # We need to indent dim_logic properly for do_run
    dim_logic_lines = dim_logic.split('\n')
    indented_dim_logic = '\n'.join(['    ' + line if line else line for line in dim_logic_lines])
    
    handler_class = """
from Autodesk.Revit.UI import IExternalEventHandler, ExternalEvent

class AutoDimLiveHandler(IExternalEventHandler):
    def __init__(self):
        self.ui = None
        self.action = None
        self.config = script.get_config()

    def Execute(self, app):
        try:
            uiapp = app
            uidoc = uiapp.ActiveUIDocument
            doc = uidoc.Document
            if self.action == 'SCAN':
                self.do_scan(doc)
            elif self.action == 'RUN':
                self.do_run(doc, uidoc)
        except Exception as e:
            import traceback
            traceback.print_exc()

    def do_scan(self, doc):
        active_view = doc.ActiveView
        if not active_view or active_view.IsTemplate:
            self.ui.lblSubTitle.Text = "Please activate a valid Project View."
            return

        assembly_name = "None"
        assembly_inst = None
        param_a = active_view.get_Parameter(BuiltInParameter.VIEW_ASSOCIATED_ASSEMBLY_INSTANCE_ID)
        if param_a and param_a.AsElementId() != ElementId.InvalidElementId:
            assembly_inst = doc.GetElement(param_a.AsElementId())
            if assembly_inst:
                assembly_name = getattr(assembly_inst, 'AssemblyTypeName', 'Assembly')

        all_elements = []
        if assembly_inst:
            for mid in assembly_inst.GetMemberIds():
                e = doc.GetElement(mid)
                if e: all_elements.append(e)
        else:
            walls_col = FilteredElementCollector(doc, active_view.Id).OfCategory(BuiltInCategory.OST_Walls).WhereElementIsNotElementType().ToElements()
            fams_col = FilteredElementCollector(doc, active_view.Id).OfClass(FamilyInstance).ToElements()
            all_elements = list(walls_col) + list(fams_col)

        walls = [e for e in all_elements if isinstance(e, Wall)]
        if not walls:
            self.ui.lblSubTitle.Text = "No Wall found in current view/assembly."
            self.ui.family_items = []
            self.ui.lstFamilies.ItemsSource = None
            return
            
        fam_dict = {}
        for e in all_elements:
            if isinstance(e, FamilyInstance):
                sym = e.Symbol
                fname = sym.FamilyName if sym else "Unknown"
                if fname not in fam_dict: fam_dict[fname] = []
                fam_dict[fname].append(e)

        saved_checked = self.config.get_option("family_checked", {})
        fam_view_models = []
        for fname in sorted(fam_dict.keys()):
            vm = FamilyItemViewModel(fname, fam_dict[fname])
            if fname in saved_checked:
                vm.IsChecked = bool(saved_checked[fname])
            fam_view_models.append(vm)

        self.ui.family_items = fam_view_models
        self.ui.lstFamilies.ItemsSource = self.ui.family_items
        self.ui.lblSubTitle.Text = "Assembly: {} | View: {}".format(assembly_name, active_view.Name)
        self.all_elements = all_elements
        self.target_wall = walls[0]
        self.ui.lblSubTitle.Foreground = System.Windows.Media.Brushes.Green

    def do_run(self, doc, uidoc):
        active_view = doc.ActiveView
        win = self.ui
        config = self.config
        all_elements = getattr(self, 'all_elements', [])
        walls = [e for e in all_elements if isinstance(e, Wall)]
        if not walls:
            forms.alert("No Wall element found. Please SCAN first.", title="Notice", warn_icon=True)
            return
        target_wall = walls[0]

        fam_dict = {}
        for e in all_elements:
            if isinstance(e, FamilyInstance):
                sym = e.Symbol
                fname = sym.FamilyName if sym else "Unknown"
                if fname not in fam_dict: fam_dict[fname] = []
                fam_dict[fname].append(e)

        fam_view_models = win.family_items

"""

    main_setup = """
    def GetName(self):
        return "AutoDimLiveHandler"

ext_handler = AutoDimLiveHandler()
ext_event = ExternalEvent.Create(ext_handler)

def main():
    doc = revit.doc
    config = script.get_config()
    
    # Collect Linear Dimension Types
    dt_collector = FilteredElementCollector(doc).OfClass(DimensionType).ToElements()
    dim_types = []
    overall_dim_type = None

    for dt in dt_collector:
        if dt.StyleType == DimensionStyleType.Linear:
            p = dt.get_Parameter(BuiltInParameter.SYMBOL_NAME_PARAM)
            dt_name = p.AsString() if p else getattr(dt, 'Name', 'Linear Dim')
            if dt_name:
                dim_types.append((dt_name, dt))
                if "4.0 ARIAL NARROW" in dt_name:
                    overall_dim_type = dt

    dim_types.sort(key=lambda item: item[0])

    # Collect Spot Elevation Types
    spot_types = []
    try:
        from Autodesk.Revit.DB import SpotDimensionType
        spot_collector = FilteredElementCollector(doc).OfClass(SpotDimensionType).ToElements()
        for st in spot_collector:
            st_name = getattr(st, 'Name', '')
            if not st_name:
                p = st.get_Parameter(BuiltInParameter.SYMBOL_NAME_PARAM)
                if p: st_name = p.AsString()
            if st_name:
                spot_types.append((st_name, st))
    except Exception:
        pass

    try:
        for dt in dt_collector:
            if hasattr(dt, 'StyleType') and str(dt.StyleType) == 'SpotElevation':
                dt_name = getattr(dt, 'Name', '')
                if not dt_name:
                    p = dt.get_Parameter(BuiltInParameter.SYMBOL_NAME_PARAM)
                    if p: dt_name = p.AsString()
                if dt_name and not any(n == dt_name for n, _ in spot_types):
                    spot_types.append((dt_name, dt))
    except Exception:
        pass

    spot_types.sort(key=lambda item: item[0])

    xaml_path = os.path.join(os.path.dirname(__file__), "ui.xaml")
    # Provide empty family items initially
    import System
    win = AutoDimAssemblyWindow(xaml_path, "None", "None", [], dim_types, spot_types, config)
    ext_handler.ui = win
    ext_handler.action = 'SCAN'
    ext_event.Raise()
    win.Show()

if __name__ == '__main__':
    main()
"""

    new_content = before_main + handler_class + indented_dim_logic + main_setup
    
    with open("script.py", "w", encoding="utf-8") as f:
        f.write(new_content)
    print("Refactoring complete.")
else:
    print("Failed to find main_start or dim_start")
