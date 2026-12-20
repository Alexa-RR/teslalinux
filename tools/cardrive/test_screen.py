"""cardrive's screen model, without a display: python3 -m unittest tools/cardrive/test_screen.py"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from screen import CarScreen, Screen  # noqa: E402

TREE = {"windows": [
    {"kind": "activity", "name": "com.waze.MainActivity", "b": [0, 0, 1072, 832], "root": {
        "c": "DecorView<FrameLayout>", "b": [0, 0, 1072, 832], "n": [
            {"c": "LinearLayout", "b": [0, 100, 1072, 200], "k": 1, "n": [
                {"c": "TextView", "b": [20, 110, 400, 150], "t": "Settings"},
                {"c": "TextView", "b": [20, 150, 400, 190], "t": "General"}]},
            {"c": "Switch<CompoundButton>", "b": [900, 110, 1000, 150], "ch": "on", "id": "sw_sound"},
            {"c": "EditText", "b": [0, 900, 500, 950], "ed": 1, "h": "Search"},
            {"c": "AndroidComposeView<ViewGroup>", "b": [0, 300, 1072, 600], "n": [
                {"c": "compose", "b": [10, 310, 300, 360], "t": "Go", "r": "Button", "k": 1}]}]}},
    {"kind": "dialog", "name": "android.app.AlertDialog", "b": [200, 300, 872, 532], "root": {
        "c": "DecorView<FrameLayout>", "b": [200, 300, 872, 532], "n": [
            {"c": "Button", "b": [700, 470, 860, 520], "t": "OK", "k": 1}]}}],
    "focus": {"c": "EditText", "id": "search", "ed": 1}}


class ScreenTest(unittest.TestCase):
    def setUp(self):
        self.s = Screen(TREE)

    def test_elements_and_refs(self):
        texts = [e.text for e in self.s.elements if e.text]
        self.assertEqual(texts, ["Settings", "General", "Go", "OK"])
        refs = [e.ref for e in self.s.elements]
        self.assertEqual(refs, list(range(1, len(refs) + 1)))

    def test_offscreen_left_out(self):
        # the EditText lies below the window: clipped away
        self.assertFalse(any(e.hint == "Search" for e in self.s.elements))

    def test_container_label_and_tap_point(self):
        row = next(e for e in self.s.elements if e.label)
        self.assertEqual(row.label, "Settings / General")
        general = self.s.find("general")[0]
        self.assertEqual(self.s.tap_point(general), row.center())

    def test_find_prefers_top_window_and_exact(self):
        self.assertEqual(self.s.find("ok")[0].text, "OK")
        self.assertEqual(self.s.find("Go")[0].role, "Button")
        self.assertEqual(self.s.find("sw_sound")[0].check, "on")
        self.assertEqual(self.s.find("nothing here"), [])

    def test_render(self):
        out = self.s.render(covered=True)
        self.assertIn("window dialog AlertDialog [200,300 672x232]", out)
        self.assertIn("Button 'Go' @155,335 k covered", out)
        self.assertIn("checked=on", out)
        self.assertIn("focus: EditText id=search (text field)", out)

    def test_covered(self):
        # a dialog: nothing under it can be reached
        self.assertTrue(all(e.covered for e in self.s.elements if e.window == 0))
        self.assertFalse(self.s.find("ok")[0].covered)
        out = self.s.render()
        self.assertNotIn("'Go'", out)
        self.assertIn("(5 elements under the top layer left out", out)
        # a sheet drawn later that takes touches over the element: covered; its own children: not
        import copy
        t = copy.deepcopy(TREE)
        del t["windows"][1]
        t["windows"][0]["root"]["n"].append({"c": "ComposeView", "b": [0, 0, 1072, 832], "k": 1, "n": [
            {"c": "compose", "b": [100, 100, 300, 140], "t": "Where to?", "k": 1}]})
        s = Screen(t)
        self.assertTrue(s.find("Settings")[0].covered)
        self.assertFalse(s.find("Where to?")[0].covered)
        sheet = next(e for e in s.elements if e.cls == "ComposeView")
        self.assertFalse(sheet.covered)

    def test_signature_changes(self):
        import copy
        t2 = copy.deepcopy(TREE)
        t2["windows"][1]["root"]["n"][0]["t"] = "Cancel"
        self.assertNotEqual(Screen(t2).signature(), self.s.signature())
        self.assertEqual(Screen(copy.deepcopy(TREE)).signature(), self.s.signature())

    def test_empty_and_null_root(self):
        self.assertIn("no app window", Screen({"windows": []}).render())
        s = Screen({"windows": [{"kind": "popup", "name": "android.view.SurfaceView", "b": [0, 0, 10, 10], "root": None}]})
        self.assertEqual(s.elements, [])


WRAPPER = {"templateInfosForScreenStack": [{"templateId": "a"}, {"templateId": "b"}], "template": {
    "$": "ListTemplate", "title": {"$": "CarText", "text": "\u200fDrive now"},
    "actionStrip": {"$": "ActionStrip", "actions": [
        {"$": "Action", "icon": {"$": "CarIcon", "icon": {"resName": "icon_close"}},
         "onClickDelegate": {"$": "OnClickDelegateImpl", "$cb": 7}}]},
    "singleList": {"$": "ItemList", "items": [
        {"$": "Row", "title": "Home", "texts": [{"$": "CarText", "text": "Main St 1"}],
         "onClickDelegate": {"$": "OnClickDelegateImpl", "$cb": 8}, "metadata": {"$": "Metadata"}},
        {"$": "Toggle", "title": "Sound", "isChecked": True,
         "onCheckedChangeDelegate": {"$": "OnCheckedChangeDelegateImpl", "$cb": 9}}]}}}


class CarScreenTest(unittest.TestCase):
    def setUp(self):
        self.c = CarScreen(WRAPPER, toasts=["Saved"])

    def test_elements(self):
        self.assertEqual([(e.ref, e.kind, e.cb, e.label) for e in self.c.elements],
                         [(1, "click", 7, "icon_close"), (2, "click", 8, "Home"), (3, "checked", 9, "Sound")])
        self.assertTrue(self.c.by_ref(3).checked)

    def test_find(self):
        self.assertEqual(self.c.find("home")[0].cb, 8)
        self.assertEqual(self.c.find("soun")[0].cb, 9)

    def test_render(self):
        out = self.c.render()
        self.assertIn("template ListTemplate, screen stack depth 2", out)
        self.assertIn("ListTemplate 'Drive now'", out)   # bidi marks taken out
        self.assertIn("c2 Row 'Home' | 'Main St 1'", out)
        self.assertIn("c3(checked) Toggle 'Sound' checked=true", out)
        self.assertNotIn("Metadata", out)
        self.assertIn("toast: 'Saved'", out)

    def test_no_template(self):
        self.assertIn("no car app template", CarScreen(None).render())


if __name__ == "__main__":
    unittest.main()
