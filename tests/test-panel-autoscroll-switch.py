#!/usr/bin/env python3
"""Checks for the auto-scroll switch.

Runs the webview block inside a tiny fake page under node and walks it through
the cases that matter: follows when on, never moves when off, a scroll-up
pauses and is not fought, only scrolling down to the bottom (or the button)
resumes. Also checks both patch functions are idempotent and that the host
block lands on the chat surfaces of a sample of extension.js.

    python3 tests/test-panel-autoscroll-switch.py
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("patcher", REPO / "patch-extension.py")
P = importlib.util.module_from_spec(spec)
spec.loader.exec_module(P)

HARNESS = r"""
const listeners = {window: {}, document: {}};
function add(map){return (t, fn) => { (map[t] = map[t] || []).push(fn); };}
let clock = 1000000;
Date.now = () => clock;
let timers = [];
globalThis.setInterval = (fn) => { timers.push(fn); return timers.length; };
function mkEl(tag){
  const e = {nodeType: 1, tagName: tag.toUpperCase(), children: [], attrs: {}, style: {}, parentNode: null,
    className: '', _l: {},
    setAttribute(k, v){ this.attrs[k] = String(v); }, getAttribute(k){ return k in this.attrs ? this.attrs[k] : null; },
    removeAttribute(k){ delete this.attrs[k]; },
    appendChild(c){ c.parentNode = this; this.children.push(c); return c; },
    insertBefore(c, ref){ c.parentNode = this; const i = ref ? this.children.indexOf(ref) : -1;
      if (i < 0) this.children.push(c); else this.children.splice(i, 0, c); return c; },
    get nextSibling(){ const s = this.parentNode.children; return s[s.indexOf(this) + 1] || null; },
    addEventListener(t, fn){ (this._l[t] = this._l[t] || []).push(fn); },
    querySelector(sel){ return sel.includes('data-cce-strike') ? strike : (sel.includes('menuButton_') ? menuBtn : null); },
    matches(sel){ return this.className.includes('messagesContainer_'); },
    closest(sel){ let n = this; while (n) { if (n.matches && n.matches(sel)) return n; n = n.parentNode; } return null; },
  };
  return e;
}
const strike = mkEl('path');
const scroller = mkEl('div'); scroller.className = 'messagesContainer_x';
scroller.clientHeight = 500; scroller.scrollHeight = 2000;
let _top = 0;                 // like a real element, scrollTop cannot go past the bottom
Object.defineProperty(scroller, 'scrollTop', {
  get(){ return Math.min(_top, scroller.scrollHeight - scroller.clientHeight); },
  set(v){ _top = Math.max(0, Math.min(v, scroller.scrollHeight - scroller.clientHeight)); }});
const child = mkEl('p'); scroller.appendChild(child);
const footer = mkEl('div'); footer.className = 'inputFooter_x';
const menuBtn = mkEl('button'); menuBtn.className = 'menuButton_x'; footer.appendChild(menuBtn);
const usage = mkEl('button'); footer.appendChild(usage);
const posted = [];
globalThis.window = {addEventListener: add(listeners.window),
  acquireVsCodeApi(){ return {postMessage(m){ posted.push(m); }}; }};
globalThis.document = {addEventListener: add(listeners.document),
  querySelectorAll(sel){ return [scroller]; },
  querySelector(sel){ return sel.includes('inputFooter_') ? footer : null; },
  createElement: mkEl, createElementNS: (ns, t) => mkEl(t)};
function fire(where, type, ev){ (listeners[where][type] || []).forEach(fn => fn(ev)); }
function tick(){ timers.forEach(fn => fn()); }
function atBottom(){ return scroller.scrollHeight - scroller.clientHeight - scroller.scrollTop <= 1; }
function userScrollTo(top){ scroller.scrollTop = top; fire('document', 'scroll', {target: scroller}); }
const out = [];
function check(name, ok){ out.push([name, !!ok]); }

__BLOCK__

const api = window.acquireVsCodeApi();
const S = globalThis.__cceAutoScroll;
const btn = () => footer.children.find(c => c.id === 'cce-autoscroll-btn');
const click = () => btn()._l.click.forEach(fn => fn({preventDefault(){}, stopPropagation(){}}));

// --- OFF: never moves the list -------------------------------------------
check('starts off', S.on === false);
tick();
check('button sits right after the command-menu button', footer.children[1] === btn() && footer.children[2] === usage);
check('button shows off', btn().attrs['data-cce-autoscroll'] === 'off');
scroller.scrollHeight = 3000; tick();
check('off: list is not moved', scroller.scrollTop === 0);

// --- ON by the host message: follows ---------------------------------------
fire('window', 'message', {data: {type: 'cce_autoscroll', on: true}});
check('host message turns it on', S.on === true && btn().attrs['data-cce-autoscroll'] === 'on');
check('on: jumps to the bottom', atBottom());
scroller.scrollHeight = 3400; tick();
check('on: follows new content', atBottom());

// --- list shrinks then grows with no input: must keep following --------------
scroller.scrollHeight = 3300; scroller.scrollTop = 2800; fire('document', 'scroll', {target: scroller});
scroller.scrollHeight = 3900; clock += 100; tick();
check('shrink then grow is not mistaken for a scroll-up', atBottom() && S.mode() === 'on');

// --- wheel up: paused before any timer can pin -------------------------------
clock += 5000;
fire('window', 'wheel', {target: child, deltaY: -3, deltaX: 0});
tick();                       // timer lands between the wheel input and the scroll event
check('wheel up: timer does not pin back', S.mode() === 'paused');
userScrollTo(scroller.scrollTop - 3);     // only 3px up: inside Build 9's old 64px band
tick(); scroller.scrollHeight = 4500; tick(); clock += 10000; tick();
check('a 3px scroll-up stays put while content streams', scroller.scrollTop === 3397 && S.mode() === 'paused');
userScrollTo(2000); tick();
check('scrolled far up: still not fought', scroller.scrollTop === 2000);
check('button shows paused', btn().attrs['data-cce-autoscroll'] === 'paused');

// --- scrolling down part way does not resume; reaching the bottom does -------
userScrollTo(2500); tick();
check('scrolling down part way stays paused', scroller.scrollTop === 2500 && S.mode() === 'paused');
userScrollTo(scroller.scrollHeight - scroller.clientHeight); tick();
check('back at the bottom resumes', S.mode() === 'on');
scroller.scrollHeight = 5000; tick();
check('follows again after resume', atBottom());

// --- scrollbar drag / text selection: no pinning while the mouse is held ------
clock += 5000;
fire('window', 'pointerdown', {target: scroller});
scroller.scrollTop -= 400; tick();
check('mouse held in the list: timer does not pin', scroller.scrollTop === 4100);
fire('document', 'scroll', {target: scroller});
fire('window', 'pointerup', {});
scroller.scrollHeight = 5600; tick();
check('scrollbar drag up pauses', scroller.scrollTop === 4100 && S.mode() === 'paused');

// --- click while paused resumes, does not switch off ---------------------------
click();
check('click while paused resumes following', S.on === true && S.mode() === 'on' && atBottom());
check('resume click does not touch the flag', posted.length === 0);

// --- PageUp outside the composer ----------------------------------------------
clock += 5000;
fire('window', 'keydown', {key: 'PageUp', target: scroller});
scroller.scrollTop -= 450; tick();
check('PageUp: timer pauses instead of pinning', scroller.scrollTop === 4650 && S.mode() === 'paused');
fire('document', 'scroll', {target: scroller});
clock += 5000;
fire('window', 'keydown', {key: 'ArrowUp', target: {tagName: 'DIV', isContentEditable: true}});
check('ArrowUp while typing in the composer is ignored', S.gesture < clock);

// --- wheel down at the very bottom resumes (nothing left to scroll) -------------
scroller.scrollTop = scroller.scrollHeight - scroller.clientHeight;
fire('window', 'wheel', {target: child, deltaY: 4, deltaX: 0});
check('wheel down at the bottom resumes', S.mode() === 'on');

// --- click while following turns it off and tells the host -----------------------
click();
check('click turns it off', S.on === false && btn().attrs['data-cce-autoscroll'] === 'off');
check('click tells the host to drop the flag', posted.length === 1 && posted[0].type === 'cce_autoscroll_set' && posted[0].on === false);
scroller.scrollHeight = 7000; tick();
check('off again: list is not moved', !atBottom());
fire('window', 'message', {data: {type: 'cce_autoscroll', on: true}});
check('a repeated host heartbeat does not undo the click', S.on === false);
fire('window', 'message', {data: {type: 'cce_autoscroll', on: false}});
fire('window', 'message', {data: {type: 'cce_autoscroll', on: true}});
check('a real flag change from outside turns it on', S.on === true && atBottom());

console.log(JSON.stringify(out));
"""

EXT_SAMPLE = (
    'let K={isVisible:()=>$.visible,isChatSurface:!0,reveal:()=>$.show(),comms:G};'
    'G.onWebviewFocused=()=>{this.lastFocusedChatSurface=K},this.webviews.add(K),this.x();'
    'let U={isVisible:()=>q.visible,isChatSurface:!0,reveal:()=>q.reveal(),comms:V};'
    'if(V.onWebviewFocused=()=>{this.lastFocusedChatSurface=U},this.webviews.add(U),Y)V.f();'
    'let z={isVisible:()=>$.visible,isChatSurface:!1,reveal:()=>$.show(),comms:W};this.webviews.add(z),this.y();'
)


def main() -> int:
    failures: list[str] = []

    def expect(name: str, ok: bool) -> None:
        print(("ok   " if ok else "FAIL ") + name)
        if not ok:
            failures.append(name)

    with tempfile.TemporaryDirectory() as tmp:
        flag = Path(tmp) / "flag"
        P.AUTOSCROLL_FLAG = flag

        # Webview block: off by default, on when the flag exists, refreshed in place.
        base = "console.log(1);"
        off, applied, _ = P.patch_autoscroll_webview(base)
        expect("webview block starts off when there is no flag", "on:false" in off and bool(applied))
        again, applied, skipped = P.patch_autoscroll_webview(off)
        expect("webview patch is idempotent", again == off and not applied and "already" in skipped[0])
        flag.write_text("on\n")
        on, applied, _ = P.patch_autoscroll_webview(off)
        expect("flag present: block refreshed to start on", "on:true" in on and "refreshed" in applied[0])
        expect("refresh leaves exactly one block", on.count(P.AUTOSCROLL_WV_START) == 1 and on.endswith(base))
        flag.unlink()

        # Host block: only the two chat surfaces, with the right panel variable.
        host, applied, _ = P.patch_autoscroll_host(EXT_SAMPLE)
        expect("host block lands on the 2 chat surfaces only", host.count(P.AUTOSCROLL_HOST_START) == 2)
        expect("host block gets each surface's own panel variable",
               "($)" + P.AUTOSCROLL_HOST_END + ",this.webviews.add(K)" in host
               and "(q)" + P.AUTOSCROLL_HOST_END + ",this.webviews.add(U)" in host)
        host2, applied, skipped = P.patch_autoscroll_host(host)
        expect("host patch is idempotent", host2 == host and not applied and "already" in skipped[0])
        expect("host block strips back to the original",
               P.AUTOSCROLL_HOST_BLOCK_RE.sub("", host) == EXT_SAMPLE)

        # Behavior of the webview block in a fake page.
        js = HARNESS.replace("__BLOCK__", off)
        script = Path(tmp) / "harness.js"
        script.write_text(js)
        for name, text in (("webview", off), ("host", host)):
            f = Path(tmp) / f"{name}.js"
            f.write_text(text if name == "webview" else "class A{m(){var G,V,Y,W,$,q;" + text + "}}")
            r = subprocess.run(["node", "--check", str(f)], capture_output=True, text=True)
            expect(f"{name} block parses", r.returncode == 0)
            if r.returncode:
                print(r.stderr)
        r = subprocess.run(["node", str(script)], capture_output=True, text=True)
        if r.returncode != 0:
            print(r.stderr)
            expect("behavior harness runs", False)
        else:
            for name, ok in json.loads(r.stdout.strip().splitlines()[-1]):
                expect(name, ok)

    print(f"\n{'FAILED: ' + str(len(failures)) if failures else 'all passed'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
