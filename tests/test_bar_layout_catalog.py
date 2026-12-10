import re
import unittest
from pathlib import Path

QS = Path(__file__).resolve().parents[1] / "config" / "quickshell"
CATALOG = QS / "Core" / "Services" / "BarWidgetCatalog.qml"
LOADER = QS / "Modules" / "Bar" / "Components" / "BarWidgetLoader.qml"
ISLAND_ITEM = QS / "Modules" / "Bar" / "Styles" / "Island" / "IslandZoneItem.qml"
ASSETS = QS / "assets"

STR_LIST = re.compile(r'"([^"]*)"')


def strings(text):
    return STR_LIST.findall(text)


def parse_widgets(text):
    """Returns {id: {"convex": [...], "island": [...], "icon": ..., ...}}."""
    start = text.index("readonly property var widgets")
    end = text.index("// Fresh copies", start)
    body = text[start:end]
    widgets = {}
    for chunk in re.split(r"\}, \{|\[\{|\}\]", body):
        id_match = re.search(r'"id":\s*"(\w+)"', chunk)
        if not id_match:
            continue
        entry = {}
        for style in ("convex", "island"):
            m = re.search(r'"%s":\s*\[([^\]]*)\]' % style, chunk)
            entry[style] = strings(m.group(1)) if m else []
        icon = re.search(r'"icon":\s*"([^"]+)"', chunk)
        entry["icon"] = icon.group(1) if icon else ""
        conflicts = re.search(r'"conflicts":\s*\[([^\]]*)\]', chunk)
        entry["conflicts"] = strings(conflicts.group(1)) if conflicts else []
        widgets[id_match.group(1)] = entry
    return widgets


def parse_aliases(text):
    m = re.search(r"readonly property var aliases:\s*\(\{(.*?)\}\)", text, re.S)
    return dict(re.findall(r'"(\w+)":\s*"(\w+)"', m.group(1)))


def parse_defaults(text):
    """Returns {style: {zone: [ids]}} from the defaults() function."""
    m = re.search(r"function defaults\(style\) \{(.*?)\n    \}\n", text, re.S)
    body = m.group(1)
    island_part, convex_part = body.split("return {", 2)[1:3]
    out = {}
    for style, part in (("island", island_part), ("convex", convex_part)):
        out[style] = {
            zone: strings(items)
            for zone, items in re.findall(r'"(left|center|right)":\s*\[([^\]]*)\]', part)
        }
    return out


class BarLayoutCatalogTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = CATALOG.read_text()
        cls.widgets = parse_widgets(cls.text)
        cls.aliases = parse_aliases(cls.text)
        cls.defaults = parse_defaults(cls.text)

    def test_catalog_is_parsed(self):
        for wid in ("logo", "workspaces", "clock", "media", "mediaOrControl",
                    "controlCenter", "notifications", "tray", "recording", "power"):
            self.assertIn(wid, self.widgets)

    def test_icons_exist(self):
        for wid, entry in self.widgets.items():
            self.assertTrue((ASSETS / (entry["icon"] + ".svg")).is_file(),
                            "%s: missing assets/%s.svg" % (wid, entry["icon"]))

    def test_convex_ids_are_handled_by_loader(self):
        loader = LOADER.read_text()
        cases = set(re.findall(r'case "(\w+)":', loader))
        for wid, entry in self.widgets.items():
            if entry["convex"]:
                self.assertIn(wid, cases,
                              "BarWidgetLoader.qml has no case for convex widget %s" % wid)

    def test_island_ids_are_handled_by_zone_item(self):
        if not ISLAND_ITEM.is_file():
            self.skipTest("Styles/Island/IslandZoneItem.qml does not exist yet")
        text = ISLAND_ITEM.read_text()
        for wid, entry in self.widgets.items():
            if entry["island"]:
                self.assertIn('"%s"' % wid, text,
                              "IslandZoneItem.qml does not handle island widget %s" % wid)

    def test_defaults_only_use_catalog_ids_in_allowed_zones(self):
        for style, layout in self.defaults.items():
            self.assertEqual(set(layout), {"left", "center", "right"})
            seen = []
            for zone, ids in layout.items():
                for wid in ids:
                    self.assertIn(wid, self.widgets, "%s default uses unknown id %s" % (style, wid))
                    self.assertIn(zone, self.widgets[wid][style],
                                  "%s default puts %s in a zone it does not allow" % (style, wid))
                    seen.append(wid)
            self.assertEqual(len(seen), len(set(seen)), "%s default repeats an id" % style)
            for wid in seen:
                for other in self.widgets[wid]["conflicts"]:
                    self.assertNotIn(other, seen, "%s default mixes %s and %s" % (style, wid, other))

    def test_aliases_map_to_catalog_ids(self):
        self.assertTrue(self.aliases)
        for alias, target in self.aliases.items():
            self.assertIn(target, self.widgets, "alias %s -> unknown %s" % (alias, target))
            self.assertNotIn(alias, self.widgets, "alias %s shadows a catalog id" % alias)

    def test_conflicts_reference_catalog_ids(self):
        for wid, entry in self.widgets.items():
            for other in entry["conflicts"]:
                self.assertIn(other, self.widgets, "%s conflicts with unknown %s" % (wid, other))


if __name__ == "__main__":
    unittest.main()
