"""Проверить чтение релиза по ссылке и сбор данных из дерева без обращения к сети."""
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from tools import build_release as build

sys.path.insert(0, str(build.SKILL / "scripts"))
from check_coverage import inspect_coverage


class LinkedRelease(unittest.TestCase):
    def test_pinned_references(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)
            version = build.build(path)
            text = (path / "SKILL.md").read_text(encoding="utf-8")
            prefix = ("https://raw.githubusercontent.com/Artemiskandirov/uchi-design-guide/"
                      f"v{version}/.agents/skills/uchi-design-guide/")
            files = build.sources()
            links = re.findall(r"\]\(([^)]+)\)", text)
            self.assertTrue(all(url.startswith("https://") for url in links))
            self.assertNotIn("/main/", text)
            for name in files:
                if name.startswith("references/"):
                    self.assertIn(prefix + name, links)
            with ZipFile(path / build.STANDALONE) as archive:
                for url in links:
                    if url.startswith(prefix):
                        local = url[len(prefix):].split("#")[0]
                        self.assertEqual(files[local], archive.read(build.NAME + "/" + local))

    def test_unknown_link_stops_build(self):
        with self.assertRaises(ValueError):
            build.linked_entry({"SKILL.md": b"[file](references/missing.md)"}, "1.2.0")

    def test_markdown_example(self):
        doc = (build.SKILL / "references/figma-tools.md").read_text(encoding="utf-8")
        sample = json.loads(re.search(r"```json\n(.+?)\n```", doc, re.DOTALL)[1])
        self.assertEqual(inspect_coverage(sample)["summary"]["passed"], 1)

    def test_no_stale_access_rule(self):
        docs = "\n".join(f.read_text(encoding="utf-8") for f in build.SKILL.rglob("*.md"))
        for phrase in ("без figma используй встроенные", "если figma недоступна, используй",
                       "пока можно проработать сценарий", "продолжай по встроенным правилам"):
            self.assertNotIn(phrase, docs.lower())


@unittest.skipUnless(shutil.which("node"), "Для проверки JS нужен Node.js")
class GeometryFromTree(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source = (build.SKILL / "scripts/collect_layout.js").read_text(encoding="utf-8")
        # Два окна, совпадение ширины с колонкой и обёрткой, другой размер, стрелка.
        fixture = """
function box(id,y,height,width=390) {
  return {id,visible:true,type:"FRAME",layoutMode:"VERTICAL",fills:[],
          absoluteBoundingBox:{x:0,y,width,height},children:[]};
}
function add(parent,...kids) {
  for(const k of kids){k.parent=parent;parent.children.push(k);}
}
function sample(mode) {
  const root=box("root",0,2200), column=box("column",0,2200);
  add(root,column);
  const wrappers=["w1","w2"];
  const bindings=[];
  for(let i=1;i<=2;i++){
    const y=i===1?0:mode==="overlap"?900:1002;
    const w=box("w"+i,y,922);
    const cap=box("c"+i,y,58);
    cap.type="TEXT";cap.characters="Step";
    const frame=box("s"+i,y+78,i===2&&mode==="crop"?418:844);
    add(column,w);add(w,cap,frame);
    add(frame,box("panel"+i,y+100,432));
    if(i===2&&mode==="hidden") frame.visible=false;
    if(i===2&&mode==="ungrouped") w.layoutMode="NONE";
    if(i===2&&mode==="lost") w.children.pop();
    if(i===2&&mode==="caption") cap.characters=" ";
    bindings.push({id:frame.id,key:"step"+i,captionId:cap.id});
  }
  add(root,box("arrow",0,24,24));
  if(mode==="unknown") add(root,box("unknown",0,723,414));
  return collectLayout(root,bindings,["column",...wrappers],["arrow"]);
}
const tests={};
for(const mode of ["ok","crop","hidden","lost","caption","unknown","overlap","ungrouped"])
  tests[mode]=sample(mode);
process.stdout.write(JSON.stringify(tests));
"""
        result = subprocess.run(["node", "-"], input=source + fixture, text=True,
                                capture_output=True, check=True)
        cls.cases = json.loads(result.stdout)
        cls.plan = [{"key": k, "base": [390, 844]} for k in ("step1", "step2")]

    def audit(self, name):
        return inspect_coverage({"plan": self.plan, "actual": self.cases[name]["actual"]})

    def test_container_is_not_a_screen(self):
        case = self.cases["ok"]
        self.assertEqual([r["id"] for r in case["actual"]], ["s1", "s2"])
        self.assertEqual(case["actual"][1]["own"], 20)
        self.assertEqual(case["actual"][1]["previous"], 80)
        self.assertEqual(self.audit("ok")["summary"]["passed"], 2)

    def test_anomalies(self):
        for name, expected in [("hidden", "unchecked"), ("lost", "missing"),
                               ("unknown", "extra"), ("crop", "failed"),
                               ("caption", "failed"), ("ungrouped", "failed")]:
            with self.subTest(name=name):
                self.assertEqual(self.audit(name)["summary"][expected], 1)
        self.assertEqual(self.cases["lost"]["unresolved"], ["s2"])
        self.assertIn("overlap", self.audit("overlap")["review"][0]["issues"])

    def test_plugin_examples_parse(self):
        doc = (build.SKILL / "references/figma-tools.md").read_text(encoding="utf-8")
        snippets = re.findall(r"```js\n(.+?)\n```", doc, re.DOTALL)
        self.assertGreaterEqual(len(snippets), 4)
        for code in snippets:
            subprocess.run(["node", "--check", "-"], text=True, check=True,
                           input="async function example(){\n" + code + "\n}")
