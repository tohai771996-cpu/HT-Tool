import re

with open("script.py", "r", encoding="utf-8") as f:
    content = f.read()

# 1. We will replace the entire do_scan and AutoDimLiveHandler to only handle RUN
handler_pattern = re.compile(r"class AutoDimLiveHandler\(IExternalEventHandler\):.*?def do_run\(self, doc, uidoc\):", re.DOTALL)

new_handler = """class AutoDimLiveHandler(IExternalEventHandler):
    def __init__(self):
        self.ui = None
        self.action = None
        self.config = script.get_config()

    def Execute(self, app):
        try:
            uiapp = app
            uidoc = uiapp.ActiveUIDocument
            doc = uidoc.Document
            if self.action == 'RUN':
                self.do_run(doc, uidoc)
        except Exception as e:
            import traceback
            traceback.print_exc()

    def do_run(self, doc, uidoc):"""

content = handler_pattern.sub(new_handler, content)

# 2. We will replace _on_scan with the full logic
scan_pattern = re.compile(r"def _on_scan\(self, sender, e\):\s+global ext_handler\s+ext_handler\.action = 'SCAN'\s+ext_event\.Raise\(\)")

new_scan = """def _on_scan(self, sender, e):
        import __main__
        from Autodesk.Revit.DB import BuiltInParameter, ElementId, FilteredElementCollector, BuiltInCategory, FamilyInstance, Wall
        import System

        uiapp = __main__.__revit__
        doc = uiapp.ActiveUIDocument.Document
        active_view = doc.ActiveView

        if not active_view or active_view.IsTemplate:
            self.lblSubTitle.Text = "Please activate a valid Project View."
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
                e_inst = doc.GetElement(mid)
                if e_inst: all_elements.append(e_inst)
        else:
            walls_col = FilteredElementCollector(doc, active_view.Id).OfCategory(BuiltInCategory.OST_Walls).WhereElementIsNotElementType().ToElements()
            fams_col = FilteredElementCollector(doc, active_view.Id).OfClass(FamilyInstance).ToElements()
            all_elements = list(walls_col) + list(fams_col)

        walls = [e_inst for e_inst in all_elements if isinstance(e_inst, Wall)]
        if not walls:
            self.lblSubTitle.Text = "No Wall found in current view/assembly."
            self.family_items = []
            self.lstFamilies.ItemsSource = None
            return
            
        fam_dict = {}
        for e_inst in all_elements:
            if isinstance(e_inst, FamilyInstance):
                sym = e_inst.Symbol
                fname = sym.FamilyName if sym else "Unknown"
                if fname not in fam_dict: fam_dict[fname] = []
                fam_dict[fname].append(e_inst)

        config = script.get_config()
        saved_checked = config.get_option("family_checked", {})
        fam_view_models = []
        for fname in sorted(fam_dict.keys()):
            vm = FamilyItemViewModel(fname, fam_dict[fname])
            if fname in saved_checked:
                vm.IsChecked = bool(saved_checked[fname])
            fam_view_models.append(vm)

        self.family_items = fam_view_models
        self.lstFamilies.ItemsSource = self.family_items
        self.lblSubTitle.Text = "Assembly: {} | View: {}".format(assembly_name, active_view.Name)
        self.lblSubTitle.Foreground = System.Windows.Media.Brushes.Green
        
        # Save elements for RUN
        global ext_handler
        ext_handler.all_elements = all_elements"""

content = scan_pattern.sub(new_scan, content)

# 3. Fix initial trigger of _on_scan so it passes fake args
main_scan_trigger = "ext_handler.action = 'SCAN'\n    ext_event.Raise()"
content = content.replace(main_scan_trigger, "win._on_scan(None, None)")

with open("script.py", "w", encoding="utf-8") as f:
    f.write(content)
