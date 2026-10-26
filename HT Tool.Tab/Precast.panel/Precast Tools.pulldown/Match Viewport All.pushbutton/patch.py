import codecs

import os
filepath = os.path.join(os.path.dirname(__file__), 'script.py')
with codecs.open(filepath, 'r', 'utf-8') as f:
    content = f.read()

# 1. Add IExternalEventHandler import
content = content.replace('from Autodesk.Revit.UI.Selection import', 'from Autodesk.Revit.UI import IExternalEventHandler, ExternalEvent\\nfrom Autodesk.Revit.UI.Selection import')

# 2. Add Handler class
handler_class = \"\"\"
class MatchViewportEventHandler(IExternalEventHandler):
    def __init__(self, window):
        self.window = window
    def Execute(self, app):
        action = getattr(self.window, 'current_action', None)
        try:
            if action == 'PICK_VP_SRC':
                self.window.do_pick_viewport_sources()
            elif action == 'PICK_VP_TGT':
                self.window.do_pick_viewport_targets()
            elif action == 'PICK_SCHED_SRC':
                self.window.do_pick_schedule_sources()
            elif action == 'PICK_SCHED_TGT':
                self.window.do_pick_schedule_targets()
            elif action == 'GO_TO_VIEW':
                self.window.do_go_to_view()
        except Exception as ex:
            self.window.log_status(str(ex))
    def GetName(self):
        return 'MatchViewportEventHandler'

\"\"\"
content = content.replace('# --- Main Window ---', handler_class + '# --- Main Window ---')

# 3. Add Topmost and Event to __init__
init_hook = '''        self.source_viewports = []'''
init_patch = '''        self.source_viewports = []
        self.Topmost = True
        self.handler = MatchViewportEventHandler(self)
        self.ext_event = ExternalEvent.Create(self.handler)'''
content = content.replace(init_hook, init_patch)

# 4. Refactor btn_pick_viewport_sources_click
vp_src = '''    def btn_pick_viewport_sources_click(self, sender, e):
        self.current_action = 'PICK_VP_SRC'
        self.ext_event.Raise()
        
    def do_pick_viewport_sources(self):
        self.Hide()
'''
content = content.replace(\"    def btn_pick_viewport_sources_click(self, sender, e):\\n        self.Hide()\\n\", vp_src)

# 5. Refactor btn_pick_viewport_targets_click
vp_tgt = '''    def btn_pick_viewport_targets_click(self, sender, e):
        self.current_action = 'PICK_VP_TGT'
        self.ext_event.Raise()

    def do_pick_viewport_targets(self):
        if not self.source_viewports:
            forms.alert(\"Chưa chọn Viewport mẫu (Source)!\")
            return
            
        selected_source = self.ViewportList.SelectedItem
        
        self.Hide()
'''
content = content.replace(\"\"\"    def btn_pick_viewport_targets_click(self, sender, e):
        if not self.source_viewports:
            forms.alert(\"Chưa chọn Viewport mẫu (Source)!\")
            return
            
        selected_source = self.ViewportList.SelectedItem
        
        self.Hide()
\"\"\", vp_tgt)

# 6. Refactor btn_pick_schedule_sources_click
sch_src = '''    def btn_pick_schedule_sources_click(self, sender, e):
        self.current_action = 'PICK_SCHED_SRC'
        self.ext_event.Raise()

    def do_pick_schedule_sources(self):
        self.Hide()
'''
content = content.replace(\"    def btn_pick_schedule_sources_click(self, sender, e):\\n        self.Hide()\\n\", sch_src)

# 7. Refactor btn_pick_schedule_targets_click
sch_tgt = '''    def btn_pick_schedule_targets_click(self, sender, e):
        self.current_action = 'PICK_SCHED_TGT'
        self.ext_event.Raise()

    def do_pick_schedule_targets(self):
        if not self.source_schedules:
            forms.alert(\"Chưa chọn Schedule mẫu (Source)!\")
            return
            
        selected_source = self.ScheduleList.SelectedItem
        
        self.Hide()
'''
content = content.replace(\"\"\"    def btn_pick_schedule_targets_click(self, sender, e):
        if not self.source_schedules:
            forms.alert(\"Chưa chọn Schedule mẫu (Source)!\")
            return
            
        selected_source = self.ScheduleList.SelectedItem
        
        self.Hide()
\"\"\", sch_tgt)

# 8. Refactor btn_row_go_to_click
goto_code = '''    def btn_row_go_to_click(self, sender, e):
        btn = sender
        item = btn.DataContext
        self.item_to_go = item
        self.current_action = 'GO_TO_VIEW'
        self.ext_event.Raise()

    def do_go_to_view(self):
        item = self.item_to_go
        if item and item.view:
            uidoc.ActiveView = item.view
'''
content = content.replace(\"\"\"    def btn_row_go_to_click(self, sender, e):
        btn = sender
        item = btn.DataContext
        if item and item.view:
            uidoc.ActiveView = item.view
\"\"\", goto_code)

# 9. Replace self.ShowDialog() with self.Show() everywhere
content = content.replace('self.ShowDialog()', 'self.Show()')
content = content.replace('MatchViewportWindow(ui_path).ShowDialog()', 'MatchViewportWindow(ui_path).Show()')

with codecs.open(filepath, 'w', 'utf-8') as f:
    f.write(content)
print('Patch applied successfully!')

