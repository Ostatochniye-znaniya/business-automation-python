"""Run against a running demo stand with python tests/browser/check_frontend.py."""

import argparse
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

PAGES = {
    "admin": (
        "admin/processes",
        "admin/access-requests",
        "admin/audit-logs",
        "admin/tech-logs",
        "admin/settings",
        "teaching-directory",
        "access-rights",
    ),
    "lpr": (
        "lpr/statistics",
        "lpr/settings",
        "access-rights",
        "lpr/list",
        "lpr/recommendations",
        "lpr/order",
        "lpr/report",
    ),
    "hod": ("hod/statistics", "hod/groups", "hod/disciplines", "hod/teachers"),
    "teacher": ("teacher/dates", "teacher/report"),
    "rod": ("dof/statistics", "dof/schedule", "dof/documents"),
    "department_responsible": ("rod/statistics", "rod/schedule"),
    "student": ("student/main",),
    "guest": ("guest",),
}


def run(base: str, output: Path | None):
    errors = []
    if output:
        output.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as runtime:
        browser = runtime.chromium.launch()
        for role, pages in PAGES.items():
            context = browser.new_context()
            page = context.new_page()
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.on(
                "response",
                lambda r: (
                    errors.append(f"{r.status} {r.url}")
                    if "/py/api/" in r.url and r.status >= 400
                    else None
                ),
            )
            page.goto(f"{base}/login")
            page.get_by_label("Роль на демостенде").select_option(role)
            page.get_by_role("button", name="Войти", exact=True).click()
            page.wait_for_url(f"{base}/{pages[0]}")
            for path in pages:
                if page.url != f"{base}/{path}":
                    page.goto(f"{base}/{path}")
                expect(page.locator(".main-container").first).to_be_visible()
                page.wait_for_load_state("networkidle")
                assert not errors, errors
                if output:
                    page.screenshot(
                        path=output / f"{role}-{path.replace('/', '-')}.png"
                    )
            page.get_by_role("button", name="Выйти", exact=True).click()
            page.wait_for_url(f"{base}/login")
            context.close()
        browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://localhost:8010/py")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    run(args.base.rstrip("/"), args.output)
