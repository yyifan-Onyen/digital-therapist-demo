"""Capture the public product UI with synthetic, locally intercepted API responses.

Requires Python 3.10+, playwright and its Chromium browser. No account, credentials,
model calls, local platform imports, or access to real conversations are needed.
"""
import argparse
import json
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import urlopen

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = "https://digital-therapist.azurewebsites.net"
PHASES = ["Assessment", "Formulation", "ERP Buy-In", "Exposure Hierarchy",
          "Exposure & Response Prevention", "Homework Review & Generalization", "Relapse Prevention"]
SNAPSHOT = {
    "turn_idx": 3,
    "adaptive_state": {"macro_state": "engagement_and_preparation", "micro_state": None, "loop_iteration": 0},
    "phases": [{"id": i + 1, "title": t, "status": "completed" if i < 2 else "active" if i == 2 else "pending"}
               for i, t in enumerate(PHASES)],
    "skill": {"skill_id": "ocd_erp", "version": "1.2.0"},
    "memory": {"archived_turn_count": 4, "topics": ["Checking", "Uncertainty"], "has_long_term_summary": True},
    "formulation": {"filled_count": 3, "total_fields": 11, "fields": [
        {"label": "Primary concern", "value": "Recurring doubt about whether the door is locked"},
        {"label": "Common trigger", "value": "Leaving home for the day"},
        {"label": "Compulsion or ritual", "value": "Returning to check the lock repeatedly"}]},
}
RECENT = [
    {"role": "user", "text": "I keep going back to check the door, even when I know I locked it."},
    {"role": "assistant", "text": "It sounds like checking brings a moment of relief, but the doubt returns. What do you notice just before you go back?"},
    {"role": "user", "text": "A feeling that something might be wrong. It makes it hard to leave."},
    {"role": "assistant", "text": "That sounds exhausting. We can take time to understand the pattern together, at your pace."},
]
MEMORY = {"recent": RECENT, "archived_turn_count": 4, "account_archive_count": 4,
          "long_term": {"summary": "Illustrative profile: recurring doubt around leaving home, followed by repeated checking. The conversation is exploring this pattern and readiness for next steps.",
                        "topics": ["Checking", "Uncertainty", "Daily routines"],
                        "reminders": ["Continue exploring the checking cycle at the user's pace."]}}
STEPS = [("safety", "Safety check"), ("plan", "Choose response"), ("evidence", "Gather evidence"),
         ("draft", "Draft reply"), ("review", "Clinical review"), ("commit", "Save progress")]
ACTIVITY = {"revision": 3, "status": "complete", "skill_id": "ocd_erp", "skill_version": "1.2.0",
            "move": "reflect", "depth": "brief", "authorized": True, "phase_id": 3, "phase_title": "ERP Buy-In",
            "steps": [{"id": key, "label": label, "status": "done"} for key, label in STEPS], "elapsed_ms": 6400}
SKILLS = {"total": 1, "items": [{"skill_id": "ocd_erp", "name": "OCD / ERP", "version": "1.2.0",
                                 "description": "Versioned domain skills for OCD / ERP."}]}
FIXTURES = {
    "/api/state": {"snapshot": SNAPSHOT},
    "/api/auth/me": {"username": "Demo profile"},
    "/api/auth/accounts": {"accounts": ["Demo profile"]},
    "/api/memory": MEMORY,
    "/api/activity": ACTIVITY,
    "/api/skills": SKILLS,
}
TABLET = {"width": 760, "height": 1000}
STILL = "*,*::before,*::after{animation:none!important;transition:none!important;caret-color:transparent!important} .stream{scroll-behavior:auto!important}"


def open_product(browser, html, viewport, scale, violations):
    """Open the product page with every request answered locally from synthetic fixtures."""
    page = browser.new_page(viewport=viewport, device_scale_factor=scale, color_scheme="light", reduced_motion="reduce")
    page.on("pageerror", lambda error: violations.append(f"page error: {error}"))

    def intercept(route):
        request = route.request
        url = urlparse(request.url)
        if url.hostname != urlparse(ORIGIN).hostname:
            violations.append(f"external request blocked: {request.url}")
            route.abort()
        elif url.path == "/":
            route.fulfill(status=200, content_type="text/html", body=html)
        elif not url.path.startswith("/api/"):
            route.fulfill(status=404, body="")
        elif request.method != "GET":
            # Capture must never sign in, send a message, reset a session, or call a model.
            violations.append(f"blocked {request.method} {url.path}")
            route.abort()
        else:
            payload = FIXTURES.get(url.path)
            route.fulfill(status=200 if payload else 404, content_type="application/json", body=json.dumps(payload or {}))

    page.route("**/*", intercept)
    page.goto(ORIGIN, wait_until="networkidle")
    page.wait_for_function("document.querySelectorAll('.message').length === 4")
    page.wait_for_function("document.querySelectorAll('#turnSteps .step[data-status=\"done\"]').length === 6")
    page.wait_for_function("document.querySelectorAll('.skill-result').length === 1")
    page.add_style_tag(content=STILL)
    # Label the session as illustrative so the capture never reads as a real person's account.
    page.evaluate("""() => {
      setConnection('demo', 'Illustrative demo');
      document.activeElement && document.activeElement.blur();
      document.getElementById('chatStream').scrollTop = 0;
    }""")
    return page


def open_care(page):
    """Open the care panel, which the product hides behind the Care button by default."""
    page.locator("#careToggle").click()
    page.wait_for_function("document.getElementById('workspace').dataset.care === 'open'")
    page.evaluate("document.activeElement && document.activeElement.blur()")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--html", type=Path, help="Capture an explicitly exported HTML file instead of the public UI")
    args = parser.parse_args()
    html = args.html.read_text() if args.html else urlopen(ORIGIN, timeout=30).read().decode()
    assets = ROOT / "assets"
    assets.mkdir(exist_ok=True)
    violations = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        # The overview keeps the hero's 1440 x 1000 frame, with the Care panel opened beside the
        # conversation, and also supplies the conversation view.
        page = open_product(browser, html, {"width": 1440, "height": 1000}, 1, violations)
        open_care(page)
        page.screenshot(path=str(assets / "platform-overview.png"))
        page.locator("#conversationPane").screenshot(path=str(assets / "module-conversation.png"))
        page.close()

        # Module crops use the product's tablet layout, where the open Care panel spans the full
        # width, at 2x so the landscape showcase stage stays sharp.
        page = open_product(browser, html, TABLET, 2, violations)
        open_care(page)
        page.locator("#guideCard").screenshot(path=str(assets / "module-care-map.png"))
        page.locator(".progress-card").screenshot(path=str(assets / "module-milestones.png"))
        page.locator("#skillLibrary").evaluate("el => { el.open = true; }")
        page.locator("#skillLibrary").screenshot(path=str(assets / "module-skills.png"))
        page.locator("#formulation").evaluate("el => { el.open = true; }")  # exclusive accordion closes the skills panel
        page.locator("#formulation").screenshot(path=str(assets / "module-formulation.png"))
        page.locator("#memoryOpen").click()
        page.locator("#longTab").click()
        page.locator("#memoryDialog").screenshot(path=str(assets / "module-memory.png"))
        page.close()
        browser.close()
    if violations:
        raise RuntimeError(f"Product capture problems: {violations}")
    print("Captured seven product views using synthetic API fixtures only.")


if __name__ == "__main__":
    main()
