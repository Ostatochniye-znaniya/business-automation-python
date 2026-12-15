"""Real HTTP and browser walkthrough using a disposable MySQL KnowledgeApp database.

Set TEST_DATABASE_URL to the initialized local knowledge_verification database.
Run after frontend build: python tests/browser/check_frontend.py --output <directory>
Requires Playwright and Microsoft Edge (or Playwright Chromium).
"""

import argparse
import asyncio
import os
import shutil
import socket
import subprocess
import sys
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

import uvicorn
from playwright.async_api import async_playwright, expect

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))


async def run(output: Path):
    from uuid import uuid4

    from sqlalchemy.engine import make_url

    url = make_url(os.environ["TEST_DATABASE_URL"])
    if url.host not in ("localhost", "127.0.0.1") or url.database != "knowledge_verification":
        raise RuntimeError("Only a local disposable knowledge_verification database is supported")
    os.environ.update(APP_ENV="test", DEMO_DATA="true", DATABASE_URL=os.environ["TEST_DATABASE_URL"],
                      S3_ENDPOINT="", API_PREFIX="/api")
    with TemporaryDirectory(prefix="knowledge-browser-") as directory:
        os.environ["REPORT_STORAGE_DIR"] = directory
        from app.core.config import get_settings
        from app.main import app
        if get_settings().S3_ENDPOINT:
            raise RuntimeError("Browser fixture requires local storage")
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        server = uvicorn.Server(
            uvicorn.Config(app, host="127.0.0.1", port=8001, log_level="warning")
        )
        task = asyncio.create_task(server.serve())
        while not server.started:
            if task.done():
                await task
                raise RuntimeError("Backend startup failed")
            await asyncio.sleep(0.05)
        from app.db.dependencies import get_db_session
        from app.db.session import engine
        from sqlalchemy.ext.asyncio import AsyncSession

        connection = await engine.connect()
        transaction = await connection.begin()
        lock = asyncio.Lock()

        async def test_session():
            async with lock, AsyncSession(connection, expire_on_commit=False, join_transaction_mode="create_savepoint") as session:
                yield session

        app.dependency_overrides[get_db_session] = test_session
        output.mkdir(parents=True, exist_ok=True)
        log = (output / "next.log").open("w", encoding="utf-8")
        process = await asyncio.create_subprocess_exec(
                shutil.which("node") or "node",
                str(ROOT / "frontend/node_modules/next/dist/bin/next"),
                "start",
                "--hostname",
                "127.0.0.1",
                "--port",
                str(port),
            cwd=ROOT / "frontend",
            stdout=log,
            stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            env={**os.environ, "NEXT_TELEMETRY_DISABLED": "1"},
        )
        base = f"http://127.0.0.1:{port}/py"
        try:
            import httpx

            async with httpx.AsyncClient() as client:
                for _ in range(200):
                    if process.returncode is not None:
                        raise RuntimeError("Next.js failed; see next.log")
                    try:
                        if (await client.get(base + "/login")).status_code == 200:
                            break
                    except httpx.HTTPError:
                        pass
                    await asyncio.sleep(0.1)
                else:
                    raise RuntimeError("Next.js startup timeout")
            async with async_playwright() as playwright:
                browser = await playwright.chromium.launch(
                    **(
                        {"channel": "msedge"}
                        if Path(
                            "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"
                        ).is_file()
                        else {}
                    )
                )
                context = await browser.new_context(viewport={"width": 1440, "height": 1000})
                page = await context.new_page()
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))

                async def login(identifier):
                    await page.goto(base + "/login")
                    await page.get_by_label("Сотрудник", exact=True).select_option(str(identifier))
                    await page.get_by_role("button", name="Войти", exact=True).click()
                    await page.wait_for_url(lambda url: "/login" not in url)
                    await expect(page.locator(".navbar-user-name")).not_to_be_empty()

                async def mutation(path, work):
                    async with page.expect_response(
                        lambda response: (
                            path in response.url
                            and response.request.method in {"POST", "PUT", "PATCH"}
                        )
                    ) as pending:
                        await work()
                    response = await pending.value
                    assert response.ok, (response.status, await response.text())

                users = await (await page.request.get(base + "/api/auth/dev-users")).json()
                await login(next(row["id"] for row in users if row["role"] == "ADMIN"))
                periods = await (await page.request.get(base + "/api/periods")).json()
                current = next(p for p in periods["items"] if p["status"] == "OPEN")
                number = f"{uuid4().hex[:8]}-ОД"
                await page.goto(base + "/lpr/order")
                await page.get_by_role(
                    "button", name="Сформировать новый приказ", exact=True
                ).click()
                dialog = page.get_by_role("dialog")
                await dialog.get_by_label("Семестр проведения проверки").select_option(str(current["id"]))
                await dialog.get_by_label("Номер приказа", exact=True).fill(number)
                await mutation(
                    "/orders",
                    lambda: dialog.get_by_role(
                        "button", name="Сохранить черновик", exact=True
                    ).click(),
                )
                row = page.get_by_role("row").filter(has_text=number)
                await row.get_by_role("button", name="Подробнее", exact=True).click()
                dialog = page.get_by_role("dialog")
                await dialog.get_by_label(
                    "Начальник отдела контроля образовательного процесса", exact=True
                ).fill("Иванов Иван Иванович")
                await dialog.get_by_label(
                    "Начальник центра по учебно-методической работе", exact=True
                ).fill("Петров Пётр Петрович")
                for label in [
                    "Дата приказа",
                    "Общий период мероприятий: начало",
                    "Общий период мероприятий: конец",
                    "1 этап — подготовка: начало",
                    "1 этап — подготовка: конец",
                    "2 этап — тестирование: начало",
                    "2 этап — тестирование: конец",
                    "Сводный отчёт / 3 этап — обработка результатов: начало",
                    "Сводный отчёт / 3 этап — обработка результатов: конец",
                    "Обучающий онлайн-семинар для сотрудников",
                    "Анкетирование: начало",
                    "Анкетирование: конец",
                    "Сводный отчёт по анкетированию до",
                    "Сдача электронных отчётов до",
                ]:
                    await dialog.get_by_label(label, exact=True).fill(date.today().isoformat())
                paper = dialog.get_by_label("Сдача бумажных отчётов до", exact=True)
                if await paper.count():
                    await paper.fill(date.today().isoformat())
                page.once("dialog", lambda modal: modal.accept())
                await mutation(
                    "/orders/",
                    lambda: dialog.get_by_role(
                        "button", name="Сформировать приказ", exact=True
                    ).click(),
                )
                async with page.expect_download() as pending:
                    await row.get_by_role("button", name="Скачать PDF", exact=True).click()
                await (await pending.value).save_as(output / "order.pdf")
                await page.screenshot(path=str(output / "orders.png"), full_page=True)
                for route in [
                    "/lpr/statistics",
                    "/lpr/order",
                    "/lpr/list",
                    "/lpr/report",
                    "/access-rights",
                    "/lpr/settings",
                    "/lpr/settings/dates",
                ]:
                    await page.goto(base + route)
                    await expect(page.locator("main h1")).to_be_visible()
                    geometry = await page.evaluate(
                        "() => {const n=document.querySelector('.navbar-container').getBoundingClientRect(),m=document.querySelector('main').getBoundingClientRect();return {gap:m.left-n.right,top:m.top,border:parseFloat(getComputedStyle(document.querySelector('.page-header')).borderBottomWidth)}}"
                    )
                    assert geometry == {"gap": 8, "top": 8, "border": 8}, (route, geometry)
                    assert await page.get_by_text("Рабочие процессы", exact=True).count() == 0
                assert not errors, errors
                print("Next.js workflow passed: orders, PDF, role pages")
                await browser.close()
        except Exception as exc:
            print("Browser failure:", repr(exc))
            raise
        finally:
            process.terminate()
            try:
                await asyncio.wait_for(process.wait(), timeout=15)
            except TimeoutError:
                process.kill()
            log.close()
            await transaction.rollback()
            await connection.close()
            app.dependency_overrides.pop(get_db_session)
            server.should_exit = True
            await task



if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    asyncio.run(run(parser.parse_args().output))
