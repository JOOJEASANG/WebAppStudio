"""Regression guard for the PDF export routes and source-recovery paths."""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

def test_all_editor_pdf_generation_routes_are_registered():
    main = ast.parse((ROOT / "backend/main.py").read_text(encoding="utf-8"))
    registrations = {
        (node.args[0].id, kw.value.value)
        for node in ast.walk(main)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
        and node.func.attr == "register_blueprint" and node.args
        and isinstance(node.args[0], ast.Name)
        for kw in node.keywords
        if kw.arg == "url_prefix" and isinstance(kw.value, ast.Constant)
    }
    assert ("pdf_bp", "/api/pdf") in registrations
    assert ("pdf_advanced_bp", "/api/pdf/advanced") in registrations
    for name, blueprint in [("pdf.py", "pdf_bp"), ("pdf_advanced.py", "pdf_advanced_bp")]:
        router = ast.parse((ROOT / "backend/routers" / name).read_text(encoding="utf-8"))
        paths = {
            node.args[0].value for node in ast.walk(router)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and node.func.attr == "route" and isinstance(node.func.value, ast.Name)
            and node.func.value.id == blueprint and node.args
            and isinstance(node.args[0], ast.Constant)
        }
        assert {"/process", "/process-storage"} <= paths

def test_pdf_export_clients_can_recover_stale_sources():
    layout = (ROOT / "js/api.js").read_text(encoding="utf-8")
    advanced = (ROOT / "js/pdf-editor-advanced/api.js").read_text(encoding="utf-8")
    assert "PDF_STORAGE_PATH_FORBIDDEN" in layout
    assert "PDF_DUPLICATE_STORAGE_PATH" in layout
    assert "!storagePaths.includes(existing.path)" in layout
    assert "!storagePaths.includes(savedPath)" in layout
    assert "PDF_ADVANCED_STORAGE_NOT_FOUND" in advanced
    assert "PDF_ADVANCED_STORAGE_FORBIDDEN" in advanced
    assert "forceFresh ? null" in advanced
    assert "/api/pdf/stage-upload" in advanced
    assert "!paths.includes(cached.path)" in advanced


def test_advanced_stage_failure_falls_back_to_direct_upload():
    import subprocess
    script = r"""
import assert from 'node:assert/strict';
import {webcrypto} from 'node:crypto';
import {processAdvancedPdf} from './js/pdf-editor-advanced/api.js';
if (!globalThis.crypto) Object.defineProperty(globalThis, 'crypto', {value:webcrypto});
globalThis.window = {};
globalThis.auth = {currentUser:{uid:'test-user',getIdToken:async()=> 'test-token'}};
globalThis.firebase = {app:()=>({options:{projectId:'test'}}),storage:()=>({ref:()=>({
  put:()=>({on:(_event,_progress,fail)=>fail({code:'storage/unauthorized'})}),
  delete:async()=>{}
})})};
const calls=[];
globalThis.fetch=async (url,opts)=>{
  calls.push(String(url));
  if (url.endsWith('/stage-upload')) return new Response(JSON.stringify({detail:'stage unavailable'}),{status:503,headers:{'content-type':'application/json'}});
  assert.ok(url.endsWith('/advanced/process'));
  assert.equal(opts.method,'POST');
  return new Response('%PDF-1.4',{headers:{'content-type':'application/pdf'}});
};
const file=new Blob(['%PDF-1.4'],{type:'application/pdf'});
const output=await processAdvancedPdf([file],{});
assert.equal(await output.text(),'%PDF-1.4');
assert.equal(calls.length,2);
assert.ok(calls[0].endsWith('/stage-upload'));
assert.ok(calls[1].endsWith('/advanced/process'));
"""
    result = subprocess.run(["node", "--input-type=module", "-e", script], cwd=ROOT, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
