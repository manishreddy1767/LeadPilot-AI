"""Capture local browser viewports in clean contexts. Never record the desktop."""
import json
import os
import socket
import subprocess
import tempfile
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = Path("data/demo-build").resolve()
VIEW = {"width": 1280, "height": 640}
SHOTS = json.loads((BASE / "shots.json").read_text())


@contextmanager
def app(script, folder):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = {k: v for k, v in os.environ.items() if not k.startswith(
        ("LANGCHAIN", "LANGSMITH", "GOOGLE_", "GEMINI_", "LEADPILOT_", "DATABASE_URL"))}
    env.update(LEADPILOT_DEMO_PATH=str(Path(folder) / "sample.db"), LANGSMITH_TRACING="false",
               LANGCHAIN_TRACING_V2="false", PYTHONPATH=str(Path.cwd()))
    with (BASE / (Path(script).stem + ".log")).open("w", encoding="utf-8") as out:
        proc = subprocess.Popen([str(Path(".venv/Scripts/python.exe")), "-B", "-m", "streamlit",
                                 "run", script, "--server.headless=true", "--server.address=127.0.0.1",
                                 "--server.port=" + str(port), "--server.fileWatcherType=none",
                                 "--client.toolbarMode=minimal", "--browser.gatherUsageStats=false"],
                                env=env, stdout=out, stderr=out, creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            for _ in range(90):
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                        break
                except OSError:
                    time.sleep(0.25)
            yield f"http://127.0.0.1:{port}"
        finally:
            proc.terminate()
            proc.wait(timeout=10)


def main():
    with ExitStack() as stack:
        folder = stack.enter_context(tempfile.TemporaryDirectory(dir=BASE, ignore_cleanup_errors=True))
        urls = [stack.enter_context(app(s, folder)) for s in ("streamlit_app.py", "demo/workbench.py")]
        pw = stack.enter_context(sync_playwright())
        browser = pw.chromium.launch(channel="chrome", headless=True,
                                     args=["--disable-background-networking"])
        stack.callback(browser.close)
        pages, starts, chapters = [], [], []
        for url in urls:
            page = browser.new_page(viewport=VIEW, record_video_dir=str(BASE),
                                    record_video_size=VIEW, color_scheme="light")
            page.set_default_timeout(14000)
            page.route("**/*", lambda route: route.continue_() if
                       route.request.url.startswith("http://127.0.0.1:") else route.abort())
            starts.append(time.monotonic())
            pages.append(page)
            page.goto(url)
            page.locator("h1").last.wait_for()
            page.wait_for_timeout(3000)
            page.screenshot(path=BASE / f"start{len(pages)}.png")
        dash, lab = pages

        def begin(page, name):
            page.bring_to_front()
            idx = pages.index(page)
            chapters.append(dict(name=name, page=idx, start=time.monotonic()-starts[idx]))
            print(name, flush=True)

        def finish(page, name):
            page.wait_for_timeout(1400)
            page.screenshot(path=BASE / f"{name}.png")
            page.wait_for_timeout(600)
            if page.locator('[data-testid="stException"]').count():
                raise RuntimeError("Application exception: " + name)
            chapters[-1]["end"] = time.monotonic() - starts[pages.index(page)]
            (BASE / "timing.json").write_text(json.dumps(chapters, indent=2))

        def click(page, locator):
            locator.scroll_into_view_if_needed()
            box = locator.bounding_box()
            page.mouse.move(box["x"]+box["width"]/2, box["y"]+box["height"]/2, steps=4)
            page.wait_for_timeout(320)
            locator.click()
            page.wait_for_timeout(850)

        def workspace(name):
            click(dash, dash.locator('[data-testid="stSidebar"] [data-testid="stSelectbox"]').first)
            click(dash, dash.get_by_role("option", name=name, exact=True))

        def section(name):
            click(lab, lab.get_by_text(name, exact=True).first)
            heading = {"Live evaluation":"Live Gemini evaluation",
                       "Routing gaps":"Four remaining routing gaps"}.get(name, name)
            lab.locator("h1").filter(has_text=heading).last.wait_for()

        begin(dash, "pipeline")
        dash.wait_for_timeout(700)
        finish(dash, "pipeline")
        begin(dash, "filter")
        click(dash, dash.locator('[data-testid="stMultiSelect"]').first.locator("input"))
        click(dash, dash.get_by_role("option", name="Hot", exact=True))
        dash.keyboard.press("Escape")
        finish(dash, "filter")
        dash.goto(urls[0] + "/?demo=details")
        dash.get_by_text("Lead register", exact=True).wait_for()
        dash.get_by_role("textbox", name="Find by name or ID").fill("Mira")
        dash.keyboard.press("Enter")
        dash.wait_for_timeout(1800)
        workspace("Lead details")
        dash.get_by_text("Manual handover", exact=True).wait_for()
        dash.screenshot(path=BASE / "before.png")
        begin(dash, "details")
        dash.wait_for_timeout(1400)
        click(dash, dash.locator('[data-testid="stForm"] [data-testid="stSelectbox"]'))
        click(dash, dash.get_by_role("option", name="Check qualification", exact=True))
        click(dash, dash.locator('[data-testid="stCheckbox"] label').first)
        click(dash, dash.get_by_role("button", name="Confirm handover"))
        dash.get_by_text("handed over. No message sent.",exact=False).first.wait_for()
        finish(dash, "details")
        begin(dash, "review")
        workspace("Human review")
        finish(dash, "review")
        begin(lab, "architecture")
        finish(lab, "architecture")
        for name, title in zip(("hot","reply","replay","warm","cold","conflict","attack","stop"),
                              ("Hot inquiry","Linked reply","Duplicate delivery","Warm inquiry",
                               "Cold inquiry","Conflicting contacts","Prompt injection","Opt-out")):
            section(title)
            begin(lab, name)
            lab.wait_for_timeout(1200)
            click(lab, lab.locator('[data-testid="stMain"] button[kind="primary"]'))
            lab.locator('[data-testid="stMetric"]').first.wait_for()
            finish(lab, name)

        for name, title in (("evaluation","Live evaluation"), ("errors","Routing gaps"), ("trace","LangSmith trace")):
            section(title)
            begin(lab, name)
            finish(lab, name)

        chapters.sort(key=lambda c: [s["name"] for s in SHOTS].index(c["name"]))
        videos = []
        for page in pages:
            video = page.video
            page.context.close()
            videos.append(video.path().name)
        (BASE / "recording.json").write_text(json.dumps(dict(videos=videos, chapters=chapters), indent=2))


if __name__ == "__main__":
    main()
