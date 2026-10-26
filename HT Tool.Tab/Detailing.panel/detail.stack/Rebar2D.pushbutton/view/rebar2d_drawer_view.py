import os
from pyrevit import forms
from rebar2d_drawer_vm import Rebar2DDrawerVM, LineStyleWrapper
from rebar_draw_service import RebarDrawService
from Autodesk.Revit.UI import TaskDialog
from Autodesk.Revit.Exceptions import OperationCanceledException

class Rebar2DDrawerView(forms.WPFWindow):
    def __init__(self, uidoc):
        xaml_file = os.path.join(os.path.dirname(__file__), 'rebar2d_drawer.xaml')
        forms.WPFWindow.__init__(self, xaml_file)
        
        self.uidoc = uidoc
        self.service = RebarDrawService(uidoc)
        self.is_draw = False
        
        # Setup ViewModel
        line_styles = [LineStyleWrapper(gs) for gs in self.service.get_line_styles()]
        self.vm = Rebar2DDrawerVM(line_styles)
        self.DataContext = self.vm
        
        # Get controls
        self.BtnDraw = self.FindName("BtnDraw")
        self.BtnClose = self.FindName("BtnClose")
        self.CmbShape = self.FindName("CmbShape")
        self.GridA = self.FindName("GridA")
        self.GridB = self.FindName("GridB")
        self.GridC = self.FindName("GridC")
        
        self.Previews = [
            self.FindName("Preview0"),
            self.FindName("Preview1"),
            self.FindName("Preview2"),
            self.FindName("Preview3"),
            self.FindName("Preview4")
        ]
        
        # Bind events
        self.BtnDraw.Click += self.on_draw
        self.BtnClose.Click += self.on_close
        self.CmbShape.SelectionChanged += self.on_shape_changed
        
    def show_dialog_custom(self):
        self.is_draw = False
        self.on_shape_changed(None, None) # Ensure visibility matches current SelectedShape
        self.show_dialog() # pyrevit built-in
        return self.is_draw

    def on_shape_changed(self, sender, args):
        shape = self.vm.SelectedShape
        from System.Windows import Visibility
        self.GridA.Visibility = Visibility.Visible if shape.RequiresA else Visibility.Collapsed
        self.GridB.Visibility = Visibility.Visible if shape.RequiresB else Visibility.Collapsed
        self.GridC.Visibility = Visibility.Visible if shape.RequiresC else Visibility.Collapsed
        
        for i, p in enumerate(self.Previews):
            if p:
                p.Visibility = Visibility.Visible if i == shape.Id else Visibility.Collapsed

    def on_close(self, sender, args):
        self.Close()

    def on_draw(self, sender, args):
        self.is_draw = True
        self.Close()
