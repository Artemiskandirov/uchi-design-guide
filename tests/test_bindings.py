"""Проверить чтение связей на небольшом дереве без доступа к Figma."""
import json
import shutil
import subprocess
import unittest

from tools import build_release as build

SCRIPTS = build.SKILL / "scripts"


@unittest.skipUnless(shutil.which("node"), "Для проверки JS нужен Node.js")
class BindingsFromTree(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source = (build.SKILL / "scripts/collect_bindings.js").read_text(encoding="utf-8")
        fixture = """
const paint=[{type:"SOLID"}], alias={id:"variable"};
function node(id,type,attrs={},children=[]) {
  const n={id,type,fillStyleId:"",fills:[],...attrs,children};
  for (const child of children) child.parent=n;
  return n;
}
function label(id,attrs={}) {
  return node(id,"TEXT",{name:"Label",textStyleId:"",fills:paint,fontSize:16,fontWeight:400,...attrs});
}
let calls=0;
function instance(id,main,children=[]) {
  return node(id,"INSTANCE",{async getMainComponentAsync(){calls++;return main;}},children);
}
const vars={boundVariables:{fontSize:[alias],fontWeight:[alias],fills:[alias]}};
const ds=node("master","COMPONENT",{remote:true,key:"row"},[label("1:2",vars)]);
node("set","COMPONENT_SET",{key:"row-set"},[ds]);
async function test(){
  const row=instance("1:1",ds,[label("I1:1;1:2")]);
  const clean=instance("1:3",ds,[label("I1:3;1:2",vars)]);
  const hidden=node("hidden","FRAME",{opacity:0},[label("ignore")]);
  const screen=node("screen","FRAME",{fills:paint},[row,clean,hidden]);
  const a=await collectBindings([screen,row,row,hidden.children[0]]);
  const count=calls;
  const local=node("local","COMPONENT",{remote:false,key:"local-key"});
  const inner=instance("I3:0;2:0",ds,[label("I3:0;2:0;1:2")]);
  const outer=instance("3:0",local,[inner]);
  const nested=await collectBindings([inner,outer]);
  const unsupported=await collectBindings([
    instance("4:0",ds,[label("I4:0;1:3")]),
    instance("4:1",null),
    instance("4:2",ds,[label("I4:2;1:2",{fontSize:Symbol(),fills:Symbol()})])
  ]);
  const styled=label("5:1",{textStyleId:"style",fillStyleId:"fg"});
  const base=node("base","COMPONENT",{key:"box",remote:true,
    fills:[{type:"SOLID",boundVariables:{color:alias}}]},[styled]);
  const changed=instance("5:0",base,[label("I5:0;5:1",{fillStyleId:"other"})]);
  changed.fills=paint;
  const b=await collectBindings([changed]);
  const block=id=>node(id,"COMPONENT",{width:320,height:48,layoutMode:"HORIZONTAL"},
    [node(id+"-icon","VECTOR"),label(id+"-text")]);
  const localRows=await collectBindings([block("a"),block("b"),
    node("variants","COMPONENT_SET",{},[block("c"),block("d")])]);
  let errors=0;
  for (const bad of [[],[null],[hidden]]) {
    try {await collectBindings(bad);} catch {errors++;}
  }
  // Импорт меняет ID эталона. Два одинаковых соседа делают путь неоднозначным.
  function nestedFrame(id,txt,sub=[]) {
    return node(id,"FRAME",{name:"Content",fills:paint},[txt,...sub]);
  }
  const remote=node("ds-parent","COMPONENT",{remote:true,key:"remote-row"},[
    nestedFrame("imported-parent",label("imported-label",vars))
  ]);
  const copy=nestedFrame("I8:1;7:4",label("I8:1;7:5"));
  const imported=instance("8:1",remote,[copy]);
  copy.parent={...imported}; // Другой объект API с тем же ID.
  const path=await collectBindings([imported]);
  const ambiguous=await collectBindings([
    instance("9:1",remote,[nestedFrame("I9:1;7:4",label("I9:1;7:5"),[label("I9:1;7:6")])])
  ]);
  return {a,count,nested,unsupported,b,localRows,errors,path,ambiguous};
}
test().then(result=>process.stdout.write(JSON.stringify(result)));
"""
        result = subprocess.run(["node", "-"], input=source + fixture, text=True,
                                capture_output=True, check=True)
        cls.data = json.loads(result.stdout)

    def test_root_is_not_a_child_or_hidden_instance(self):
        frame, child, hidden = self.data["a"]["roots"]
        self.assertEqual((frame["source"], frame["root"]), ("none", None))
        self.assertEqual((child["source"], child["root"], child["setKey"]),
                         ("remote", "row", "row-set"))
        self.assertNotIn("root", hidden)
        self.assertEqual(self.data["count"], 2)

    def test_visible_unique_and_proven_loss_only(self):
        a = self.data["a"]
        self.assertEqual(a["summary"]["visible"], 5)
        self.assertEqual(a["summary"]["texts"], 2)
        self.assertEqual(a["summary"]["manualBackgrounds"], 1)
        self.assertEqual(a["fields"]["textStyle"], {"unbound": 2})
        for key in ("color", "fontSize", "fontWeight"):
            self.assertEqual(a["fields"][key], {"lost": 1, "bound": 1})
        self.assertEqual({e["id"] for e in a["examples"] if e["code"] == "lost"},
                         {"I1:1;1:2"})

    def test_closest_component_in_local_wrapper(self):
        data = self.data["nested"]
        self.assertEqual(data["summary"]["lost"], 3)
        self.assertEqual(data["roots"][1]["source"], "local")
        self.assertIsNone(data["roots"][1]["root"])

    def test_missing_id_mixed_and_missing_master(self):
        data = self.data["unsupported"]
        self.assertEqual(data["fields"]["color"], {"unknown": 2})
        self.assertEqual(data["fields"]["fontSize"], {"unknown": 2})
        self.assertEqual(data["fields"]["component"], {"unknown": 1})
        self.assertNotIn("root", data["roots"][1])

    def test_changed_binding_differs_from_manual_fill(self):
        fields = self.data["b"]["fields"]
        self.assertEqual(fields["background"], {"lost": 1})
        self.assertEqual(fields["color"], {"changed": 1})
        self.assertEqual(fields["textStyle"], {"lost": 1})

    def test_imported_source_path_reported_separately(self):
        data = self.data["path"]
        self.assertEqual(data["byPath"]["color"], {"lost": 1})
        self.assertEqual(data["fields"]["fontSize"], {"lost": 1})
        self.assertEqual(data["byPath"]["background"], {"unbound": 1})
        self.assertTrue(all(ex["viaPath"] for ex in data["examples"]))

    def test_same_name_is_not_a_match(self):
        data = self.data["ambiguous"]
        self.assertEqual(data["byPath"], {})
        self.assertEqual(data["fields"]["color"], {"unknown": 2})

    def test_collector_feeds_rebuild_without_substituting_a_nested_key(self):
        import sys
        # Кнопка или строка в составе ручной рамки не заменяет весь блок.
        frame, child, _ = self.data["a"]["roots"]
        plan = [{"key": "first", "search": "found", "component": "row", "checks": []}]
        for root, expected in ((frame, "failed"), (child, "passed")):
            actual = [{"key": "first", "id": root["id"], "root": root["root"]}]
            result = subprocess.run([sys.executable, "-B", str(SCRIPTS / "check_rebuild.py")],
                                    input=json.dumps({"plan": plan, "actual": actual}),
                                    text=True, capture_output=True)
            self.assertEqual(result.returncode, int(expected == "failed"))
            self.assertEqual(json.loads(result.stdout)["summary"][expected], 1)

    def test_candidates_exclude_variants(self):
        self.assertEqual(self.data["localRows"]["duplicates"], [["a", "b"]])

    def test_empty_selection_is_not_a_pass(self):
        self.assertEqual(self.data["errors"], 3)


if __name__ == "__main__":
    unittest.main()
