# -*- coding: utf-8 -*-
import sys
import os
import codecs
import clr

clr.AddReference("PresentationCore")
clr.AddReference("PresentationFramework")
clr.AddReference("System.Windows.Forms")

import System.Windows.Media as Media
from System.Windows.Forms import ColorDialog, DialogResult
from pyrevit import forms, script
from Autodesk.Revit.DB import Color as RevitColor

# ==============================================================================
# RULE 10: pyRevit v7.0.0 Multi-workstation Self-Healing Monkey-Patch
# ==============================================================================
try:
    if hasattr(forms, "WPFWindow"):
        _orig_contrast = getattr(forms.WPFWindow, "apply_contrast_foregrounds", None)
        if _orig_contrast:
            def _safe_contrast(self):
                try:
                    res = self.Resources
                    if res:
                        fg = res.get("pyRevitWindowForegroundBrush", None)
                        bg = res.get("pyRevitWindowBackgroundBrush", None)
                        if fg is None or not hasattr(fg, "Color") or bg is None or not hasattr(bg, "Color"):
                            return
                        _orig_contrast(self)
                except Exception:
                    pass
            forms.WPFWindow.apply_contrast_foregrounds = _safe_contrast
except Exception:
    pass


class ComboItemWrapper(object):
    def __init__(self, name, item_id):
        self.Name = name
        self.Id = item_id


class LinkItemWrapper(object):
    def __init__(self, display_name, full_name, elem_id, cat_tag, badge_hex, is_selected=True):
        self.DisplayName = display_name
        self.FullName = full_name
        self.Id = elem_id
        self.CategoryTag = cat_tag
        self.BadgeColor = Media.SolidColorBrush(Media.ColorConverter.ConvertFromString(badge_hex))
        self.IsSelected = is_selected


class ViewItemWrapper(object):
    def __init__(self, display_name, view_elem, type_tag, badge_hex, is_selected=False):
        self.DisplayName = display_name
        self.View = view_elem
        self.Id = view_elem.Id
        self.ViewTypeTag = type_tag
        self.TypeBadgeColor = Media.SolidColorBrush(Media.ColorConverter.ConvertFromString(badge_hex))
        self.IsSelected = is_selected


class OverrideLinksView(forms.WPFWindow):
    def __init__(self, xaml_path, link_items, view_items, active_view, line_patterns):
        # Load XAML safely with codecs UTF-8 No BOM (Rule 2 & 12)
        with codecs.open(xaml_path, 'r', 'utf-8-sig') as f:
            xaml_str = f.read().strip()
        if xaml_str.startswith(u'\ufeff'):
            xaml_str = xaml_str[1:]

        forms.WPFWindow.__init__(self, xaml_str, literal_string=True)

        self.config = script.get_config("OverrideFileLinks")
        self.is_accepted = False
        self.is_reset = False

        self.all_links = link_items
        self.all_views = view_items
        self.active_view = active_view

        self.selected_links = []
        self.selected_views = []

        # Colors
        self.proj_line_color = None
        self.cut_line_color = None

        self._init_ui(line_patterns)

    def _init_ui(self, line_patterns):
        # 1. Links List
        self.LstLinks.ItemsSource = self.all_links
        self._update_link_count()

        self.TxtSearchLinks.TextChanged += self._on_link_search
        self.BtnSelectAllLinks.Click += self._on_select_all_links
        self.BtnSelectNoneLinks.Click += self._on_select_none_links

        # 2. Views List
        if self.active_view:
            self.RadActiveView.Content = u"Chỉ áp dụng Active View: {}".format(self.active_view.Name)
        else:
            self.RadActiveView.IsEnabled = False
            self.RadMultipleViews.IsChecked = True

        self.LstViews.ItemsSource = self.all_views
        self._update_view_count()

        self.RadActiveView.Checked += self._on_view_mode_changed
        self.RadMultipleViews.Checked += self._on_view_mode_changed

        self.TxtSearchViews.TextChanged += self._on_view_search
        self.BtnSelectAllViews.Click += self._on_select_all_views
        self.BtnSelectNoneViews.Click += self._on_select_none_views

        # 3. ComboBox Line Weights (1-16 + No Override)
        weights = [ComboItemWrapper("[No Override]", -1)]
        for i in range(1, 17):
            weights.append(ComboItemWrapper(str(i), i))
        self.CboProjLineWeight.ItemsSource = weights
        self.CboProjLineWeight.SelectedIndex = 0
        self.CboCutLineWeight.ItemsSource = weights
        self.CboCutLineWeight.SelectedIndex = 0

        # 4. ComboBox Line Patterns
        lp_items = [ComboItemWrapper("[No Override]", None), ComboItemWrapper("[Solid]", -1)]
        for lp in sorted(line_patterns, key=lambda p: p.Name):
            lp_items.append(ComboItemWrapper(lp.Name, lp.Id))
        self.CboProjLinePattern.ItemsSource = lp_items
        self.CboProjLinePattern.SelectedIndex = 0
        self.CboCutLinePattern.ItemsSource = lp_items
        self.CboCutLinePattern.SelectedIndex = 0

        # 5. Transparency Slider
        self.SldTransparency.ValueChanged += self._on_transparency_changed

        # 6. Color Pickers
        self.BtnProjLineColor.Click += self._on_pick_proj_line_color
        self.BtnCutLineColor.Click += self._on_pick_cut_line_color

        # 7. Action Buttons
        self.BtnApply.Click += self._on_apply
        self.BtnReset.Click += self._on_reset
        self.BtnClose.Click += self._on_close

        # Load Saved Config
        self._load_config()

    def _update_link_count(self):
        cnt = len(self.all_links)
        self.LblLinkCount.Text = u"{} file link".format(cnt)

    def _update_view_count(self):
        cnt = len(self.all_views)
        self.LblViewCount.Text = u"{} view/template".format(cnt)

    def _on_link_search(self, sender, args):
        kw = self.TxtSearchLinks.Text.lower().strip()
        if not kw:
            self.LstLinks.ItemsSource = self.all_links
        else:
            self.LstLinks.ItemsSource = [item for item in self.all_links if kw in item.DisplayName.lower() or kw in item.CategoryTag.lower()]

    def _on_select_all_links(self, sender, args):
        for item in self.LstLinks.ItemsSource:
            item.IsSelected = True
        self.LstLinks.Items.Refresh()

    def _on_select_none_links(self, sender, args):
        for item in self.LstLinks.ItemsSource:
            item.IsSelected = False
        self.LstLinks.Items.Refresh()

    def _on_view_search(self, sender, args):
        kw = self.TxtSearchViews.Text.lower().strip()
        if not kw:
            self.LstViews.ItemsSource = self.all_views
        else:
            self.LstViews.ItemsSource = [v for v in self.all_views if kw in v.DisplayName.lower() or kw in v.ViewTypeTag.lower()]

    def _on_select_all_views(self, sender, args):
        for item in self.LstViews.ItemsSource:
            item.IsSelected = True
        self.LstViews.Items.Refresh()

    def _on_select_none_views(self, sender, args):
        for item in self.LstViews.ItemsSource:
            item.IsSelected = False
        self.LstViews.Items.Refresh()

    def _on_view_mode_changed(self, sender, args):
        is_multi = self.RadMultipleViews.IsChecked
        self.TxtSearchViews.IsEnabled = is_multi
        self.LstViews.IsEnabled = is_multi
        self.BtnSelectAllViews.IsEnabled = is_multi
        self.BtnSelectNoneViews.IsEnabled = is_multi

    def _on_transparency_changed(self, sender, args):
        val = int(self.SldTransparency.Value)
        self.LblTransparencyVal.Text = u"{}%".format(val)

    def _pick_color_dialog(self, current_btn):
        dlg = ColorDialog()
        dlg.FullOpen = True
        if dlg.ShowDialog() == DialogResult.OK:
            c = dlg.Color
            wpf_color = Media.Color.FromArgb(255, c.R, c.G, c.B)
            current_btn.Background = Media.SolidColorBrush(wpf_color)
            current_btn.Foreground = Media.SolidColorBrush(Media.Color.FromArgb(255, 255 - c.R, 255 - c.G, 255 - c.B))
            current_btn.Content = u"RGB({}, {}, {})".format(c.R, c.G, c.B)
            return RevitColor(c.R, c.G, c.B)
        return None

    def _on_pick_proj_line_color(self, sender, args):
        col = self._pick_color_dialog(self.BtnProjLineColor)
        if col:
            self.proj_line_color = col

    def _on_pick_cut_line_color(self, sender, args):
        col = self._pick_color_dialog(self.BtnCutLineColor)
        if col:
            self.cut_line_color = col

    def _load_config(self):
        try:
            self.ChkHalftone.IsChecked = getattr(self.config, 'halftone', False)
            trans = getattr(self.config, 'transparency', 0)
            self.SldTransparency.Value = trans
            self.LblTransparencyVal.Text = u"{}%".format(int(trans))

            pw = getattr(self.config, 'proj_weight', -1)
            for i, itm in enumerate(self.CboProjLineWeight.ItemsSource):
                if itm.Id == pw:
                    self.CboProjLineWeight.SelectedIndex = i
                    break

            cw = getattr(self.config, 'cut_weight', -1)
            for i, itm in enumerate(self.CboCutLineWeight.ItemsSource):
                if itm.Id == cw:
                    self.CboCutLineWeight.SelectedIndex = i
                    break
        except Exception:
            pass

    def _save_config(self):
        try:
            self.config.halftone = bool(self.ChkHalftone.IsChecked)
            self.config.transparency = int(self.SldTransparency.Value)
            pw = self.CboProjLineWeight.SelectedItem
            self.config.proj_weight = pw.Id if pw else -1
            cw = self.CboCutLineWeight.SelectedItem
            self.config.cut_weight = cw.Id if cw else -1
            script.save_config()
        except Exception:
            pass

    def _collect_targets(self):
        self.selected_links = [item for item in self.all_links if item.IsSelected]
        if not self.selected_links:
            forms.alert(u"Vui lòng tích chọn ít nhất 1 File Link để áp dụng!", exitscript=False)
            return False

        if self.RadActiveView.IsChecked:
            if not self.active_view:
                forms.alert(u"Không có Active View hợp lệ!", exitscript=False)
                return False
            self.selected_views = [self.active_view]
        else:
            self.selected_views = [item.View for item in self.all_views if item.IsSelected]
            if not self.selected_views:
                forms.alert(u"Vui lòng tích chọn ít nhất 1 View hoặc View Template để áp dụng!", exitscript=False)
                return False

        return True

    def _on_apply(self, sender, args):
        if not self._collect_targets():
            return
        self._save_config()
        self.is_accepted = True
        self.is_reset = False
        self.Close()

    def _on_reset(self, sender, args):
        if not self._collect_targets():
            return
        self.is_accepted = True
        self.is_reset = True
        self.Close()

    def _on_close(self, sender, args):
        self.Close()
