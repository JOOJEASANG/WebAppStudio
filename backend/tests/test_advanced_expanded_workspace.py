"""Exercise physical paper invariance and edit handles beyond the paper."""
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[2]


def test_expanded_workspace_keeps_physical_paper_and_edit_coordinates():
    script = r"""
import assert from 'node:assert/strict';
import {advancedState, serializeSettings} from './js/pdf-editor-advanced/state.js';
import {workspaceGeometry, renderPagePreview, sourceNormalizedFromBacking} from './js/pdf-editor-advanced/preview.js';

const pt = 72 / 25.4;
const close = (actual, expected, tolerance = .03) => assert.ok(Math.abs(actual-expected) < tolerance, `${actual} != ${expected}`);
const paper = {x:0,y:0,width:210*pt,height:297*pt};
const source = {x:-3*pt,y:-3*pt,width:216*pt,height:303*pt};
const full = workspaceGeometry(paper,source,null,true);
for (const value of Object.values(full.overflow)) close(value,3);
assert.ok(full.x < source.x && full.y < source.y);
assert.ok(full.x+full.width > source.x+source.width);
assert.ok(full.y+full.height > source.y+source.height);
assert.deepEqual({...workspaceGeometry(paper,source,null,false),overflow:null,needsSpace:null},
  {...paper,overflow:null,needsSpace:null});
const trim = {x:-40*pt,y:0,width:290*pt,height:297*pt};
assert.ok(workspaceGeometry(paper,source,trim,true).x < trim.x);

function makeCanvas(){
  const canvas = {width:1,height:1,style:{}};
  const ctx = new Proxy({canvas}, {get:(target,key)=>key in target?target[key]:(()=>{})});
  canvas.getContext=()=>ctx;
  return canvas;
}
globalThis.document={createElement:()=>makeCanvas()};
globalThis.window={devicePixelRatio:1};
advancedState.documents=[{getPage:async()=>({
  getViewport:({scale})=>({width:216*pt*scale,height:303*pt*scale}),
  render:()=>({promise:Promise.resolve()})
})}];
Object.assign(advancedState.paper,{preset:'a4',landscape:false});
const page={id:'p',fileIndex:0,pageIndex:0,widthPt:216*pt,heightPt:303*pt,rotation:0,
  fineRotation:0,crop:{left:0,right:0,top:0,bottom:0},scale:1,offsetX:0,offsetY:0,eraseRegions:[]};
advancedState.pages=[page];advancedState.selectedId='p';
const before=JSON.stringify(serializeSettings());
const edit=await renderPagePreview(page,makeCanvas(),{expanded:true});
const output=await renderPagePreview(page,makeCanvas(),{expanded:false});
assert.ok(edit.dest.x>0 && edit.dest.y>0);
assert.ok(edit.dest.x+edit.dest.width<edit.canvasWidth);
assert.ok(edit.dest.y+edit.dest.height<edit.canvasHeight);
assert.ok(output.dest.x<0 && output.dest.y<0);
close(edit.dest.width/edit.paper.width,216/210);
close(output.dest.width/output.paper.width,216/210);
close(edit.dest.height/edit.paper.height,303/297);
close(output.dest.height/output.paper.height,303/297);
for (const value of Object.values(edit.overflow)) close(value,3);
const start=sourceNormalizedFromBacking({x:edit.dest.x,y:edit.dest.y},edit);
close(start.x,0);close(start.y,0);
const end=sourceNormalizedFromBacking({x:edit.dest.x+edit.dest.width,y:edit.dest.y+edit.dest.height},edit);
close(end.x,1);close(end.y,1);
assert.equal(JSON.stringify(serializeSettings()),before,'preview must not alter export settings');
page.offsetX=10;
const shifted=await renderPagePreview(page,makeCanvas(),{expanded:true});
close(shifted.overflow.right,13);
close(shifted.overflow.left,0);
assert.ok(shifted.dest.x+shifted.dest.width<shifted.canvasWidth);
"""
    result = subprocess.run(["node", "--input-type=module", "-e", script],
                            cwd=ROOT, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr


def test_workspace_toggle_and_paper_relative_overlay_contract():
    html = (ROOT / "pdf-editor-advanced/index.html").read_text(encoding="utf-8")
    app = (ROOT / "js/pdf-editor-advanced/app.js").read_text(encoding="utf-8")
    overlays = (ROOT / "js/pdf-editor-advanced/page-overlays.js").read_text(encoding="utf-8")
    assert 'id="workspaceEditViewBtn"' in html
    assert 'id="workspaceOutputViewBtn"' in html
    assert 'id="workspaceOverflowNotice"' in html
    assert "frame.hidden = !expandedWorkspace" in app
    assert "paper.width*sx" in overlays
    assert "paper.height*sy" in overlays
