"""Optional real-browser acceptance against a local Docify server.

No database writes by default. --owned-database enables writes only when the
server's configured destination is the named disposable UI-test namespace.
Requires Playwright plus a prepared Chromium installation.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
from urllib.parse import urlparse
from urllib.request import urlopen


def run(base_url, *, executable=None, output=None, enhanced=False, owned_database=None):
    from playwright.sync_api import expect, sync_playwright
    if urlparse(base_url).hostname not in {"localhost", "127.0.0.1"}:
        raise ValueError("Browser acceptance requires a local server")
    with urlopen(base_url + "/api/health") as response:
        health = json.load(response)
    if owned_database is not None:
        if not re.fullmatch(r"docify_test_ui_[a-f0-9]{32}", owned_database) or health["destination"] != {"database": owned_database, "collection": "records"}:
            raise ValueError("Live UI writes require the exact configured disposable test destination")
    if output:
        output = Path(output); output.mkdir(parents=True, exist_ok=True)
    errors = []
    failed_requests = []
    schema = {"record_key": "record_id", "fields": [
        {"name": "record_id", "type": "string", "required": True, "nullable": False}, {"name": "price", "type": "number"}]}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, executable_path=executable, args=["--no-sandbox"])
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            page.set_default_timeout(20_000)
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("response", lambda response: failed_requests.append(response.url) if "/api/" in response.url and response.status >= 400 else None)
            page.goto(base_url, wait_until="networkidle")
            page.get_by_text(health["version"], exact=True).first.wait_for()
            assert page.locator("#demo").count() == 0
            if output: page.screenshot(path=str(output / "home.png"), full_page=True)
            if enhanced:
                page.locator(".matching-options summary").click()
                page.locator("#matching-method").select_option("enhanced")
                page.locator("#reference-file").set_input_files({"name": "reference.csv", "mimeType": "text/csv", "buffer": b"record_id,price\nREF-01,30\nREF-02,45"})
            page.locator("#schema-file").set_input_files({"name": "schema.json", "mimeType": "application/json", "buffer": json.dumps(schema).encode()})
            page.locator("#files").set_input_files({"name": "orders.csv", "mimeType": "text/csv", "buffer": b"record_id,amount\nA-001,15\nA-002,20"})
            page.locator("#analyze").click()
            page.locator("#mapping-list table").wait_for()
            if enhanced:
                assert page.locator("#mapping-list input[type=checkbox]:checked").count() == 0
                assert "model" in page.locator("#matching-origin").inner_text()
                expect(page.locator("#review-count")).to_have_text("2 TO CONFIRM")
            for source, target in [("record_id", "record_id"), ("amount", "price")]:
                page.get_by_label(f"Target for orders.csv: {source}", exact=True).select_option(target)
            page.locator("#mapping-list summary").first.click()
            page.locator("#approved").check()
            page.locator("#validate").click()
            page.locator("#result-stats").get_by_text("ACCEPTED", exact=True).wait_for()
            assert page.locator("#import-button").is_disabled()
            if output: page.screenshot(path=str(output / "review.png"), full_page=True)
            if owned_database:
                page.locator("#compare-button").click()
                page.locator("#database-review-panel").wait_for()
                page.locator("#confirm-db-changes").check()
                page.locator("#confirm-import").check()
                page.locator("#import-button").click()
                page.locator("#import-summary").get_by_role("heading", name="Import completed", exact=True).wait_for()
                expect(page.locator("#history-detail-stats .stat").filter(has_text="INSERTED").locator("strong")).to_have_text("2")
                page.get_by_role("button", name="Compare current database state", exact=True).click()
                expect(page.locator("#database-change-stats .stat").filter(has_text="UNCHANGED").locator("strong")).to_have_text("2")
                page.locator("#confirm-db-changes").check()
                page.locator("#confirm-import").check()
                page.locator("#import-button").click()
                expect(page.locator("#import-result")).to_contain_text('"attempted": 0')
                expect(page.locator("#history-detail-stats .stat").filter(has_text="UNCHANGED").locator("strong")).to_have_text("2")
                if output: page.screenshot(path=str(output / "import.png"), full_page=True)
            page.locator("#design-advice summary").click()
            for layout in ["references", "embed-main", "embed-related"]:
                for operation in ["lookup", "parent_read", "related_read", "summary", "update", "insert"]:
                    page.locator(f"#cost-{layout}-{operation}").fill("1" if layout == "references" else "2")
                page.locator(f"#document-{layout}").fill("10")
                if layout != "references": page.locator(f"#children-{layout}").fill("100")
            page.locator("#design-equivalent").check()
            page.get_by_role("button", name="Compare supplied layout costs", exact=True).click()
            page.get_by_role("heading", name="Lowest supplied weighted cost: Separate collections", exact=True).wait_for()
            if output: page.screenshot(path=str(output / "advisor.png"), full_page=True)
            page.set_viewport_size({"width": 390, "height": 844})
            page.evaluate("window.scrollTo(0,0)")
            if output: page.screenshot(path=str(output / "mobile.png"))
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), "Page overflows mobile viewport"
            assert not errors, errors
            assert not failed_requests, failed_requests
        except Exception:
            print(json.dumps({"notice": page.locator("#notice").inner_text(), "browser_errors": errors, "failed_api_requests": failed_requests, "destination": [page.locator("#compare-database").input_value(), page.locator("#compare-collection").input_value()]}), flush=True)
            if output: page.screenshot(path=str(output / "failure.png"), full_page=True)
            raise
        finally:
            browser.close()
    return {"browser_errors": errors, "failed_api_requests": failed_requests, "upload_review_preview": "passed",
            "enhanced_unapproved_proposals": enhanced, "live_import_and_zero_write_replay": bool(owned_database),
            "cost_advisor": "passed", "mobile_overflow": "none"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--browser-executable")
    parser.add_argument("--output")
    parser.add_argument("--enhanced", action="store_true")
    parser.add_argument("--owned-database")
    args = parser.parse_args()
    print(json.dumps(run(args.base_url.rstrip("/"), executable=args.browser_executable, output=args.output,
                         enhanced=args.enhanced, owned_database=args.owned_database), indent=2))


def run_stock_layout(base_url, *, executable, owned_database, output=None, recover_bad_key=False, existing_collection=None):
    """Exercise real composite-key selection, measurement and saved flat pipeline reuse."""
    from playwright.sync_api import expect, sync_playwright
    if urlparse(base_url).hostname not in {"localhost", "127.0.0.1"} or not re.fullmatch(r"docify_test_ui_[a-f0-9]{32}", owned_database):
        raise ValueError("Stock browser acceptance requires an owned local test namespace")
    fixtures = Path(__file__).parent / "fixtures" / "stock-quotes"
    errors = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=executable, headless=True, args=["--no-sandbox"])
        try:
            page = browser.new_page(viewport={"width":1440,"height":1000}); page.set_default_timeout(30_000)
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(base_url, wait_until="networkidle")
            page.locator("#files").set_input_files([str(f) for f in sorted(fixtures.glob("*.csv"))])
            page.locator("#analyze").click(); page.locator("#mapping-list table").first.wait_for()
            page.get_by_label("Record key: ticker", exact=True).check()
            if not recover_bad_key:
                page.get_by_label("Record key: date", exact=True).check()
                expect(page.locator("#identity-note")).to_contain_text("ticker + date")
            for checkbox in page.locator("#mapping-list input[type=checkbox]").all(): checkbox.check()
            page.locator("#approved").check(); page.locator("#validate").click()
            expect(page.locator("#result-stats .stat").filter(has_text="ACCEPTED").locator("strong")).to_have_text("5" if recover_bad_key else "506")
            if recover_bad_key: expect(page.locator("#identity-warning")).to_contain_text("501 rows conflict")
            page.locator("#compare-database").fill(owned_database); page.locator("#compare-collection").fill(existing_collection or ("quotes_recovered" if recover_bad_key else "quotes"))
            expect(page.locator("#layout-goal")).to_have_value("workload")
            expect(page.locator("#layout-search")).to_have_value("auto")
            expect(page.locator("#layout-update")).to_have_value("open")
            page.locator("#layout-temporary").check(); page.locator("#measure-layout").click()
            expect(page.locator("#layout-result")).to_be_visible(timeout=130_000)
            assert page.locator("#layout-result table tr").count() >= 4
            expect(page.locator("#database-review-panel")).to_be_visible()
            expect(page.locator("#import-button")).to_have_text("Approve & import optimized batch")
            expect(page.locator("#import-button")).to_be_enabled()
            expect(page.locator("#confirm-import")).not_to_be_visible()
            expect(page.locator("#confirm-db-changes")).not_to_be_visible()
            if existing_collection:
                assert page.locator("#compare-collection").input_value().startswith(existing_collection+"_optimized_")
                expect(page.locator("#layout-result")).to_contain_text("automatically selected")
            if recover_bad_key:
                expect(page.locator("#layout-result")).to_contain_text("501 previously rejected records recovered")
                expect(page.locator("#identity-note")).to_contain_text("ticker + date")
                expect(page.locator("#result-stats .stat").filter(has_text="REJECTED").locator("strong")).to_have_text("0")
            expect(page.locator("#result-stats .stat").filter(has_text="LOGICAL RECORDS").locator("strong")).to_have_text("506")
            count = int(page.locator("#result-stats .stat").filter(has_text="STORAGE DOCUMENTS").locator("strong").inner_text())
            page.locator("#pipeline-name").fill("Stock quote workflow"); page.locator("#pipeline-save").click()
            expect(page.locator("#pipeline-active")).to_contain_text("Saved Stock quote workflow")
            expect(page.locator("#database-review-panel")).to_be_visible()
            expect(page.locator("#database-change-stats .stat").filter(has_text="NEW").locator("strong")).to_have_text(str(count))
            if recover_bad_key: expect(page.locator("#pipeline-active")).to_contain_text("Saved Stock quote workflow")
            page.locator("#import-button").click()
            expect(page.locator("#import-summary h4")).to_have_text("Import completed")
            assert page.locator("#import-summary .stage-timings").count() == 1
            page.get_by_role("button", name="Compare current database state", exact=True).click()
            expect(page.locator("#database-change-stats .stat").filter(has_text="UNCHANGED").locator("strong")).to_have_text(str(count))
            page.locator("#import-button").click()
            expect(page.locator("#import-result")).to_contain_text('"attempted": 0')
            # Reapply the saved append workflow, retaining composite keys and selected shape.
            page.locator("#pipeline-match").click(); expect(page.locator("#pipeline-bindings-panel")).to_be_visible()
            page.locator("#pipeline-inspect").click(); expect(page.locator("#pipeline-drift")).not_to_have_text("")
            page.locator("#pipeline-ack").check(); page.locator("#pipeline-apply").click()
            expect(page.locator("#pipeline-active")).to_contain_text("Loaded Stock quote workflow")
            page.locator("#approved").check(); page.locator("#validate").click()
            expect(page.locator("#result-stats .stat").filter(has_text="STORAGE DOCUMENTS").locator("strong")).to_have_text(str(count))
            page.locator("#compare-button").click()
            expect(page.locator("#database-change-stats .stat").filter(has_text="UNCHANGED").locator("strong")).to_have_text(str(count))
            if output:
                output=Path(output);output.mkdir(parents=True,exist_ok=True);page.screenshot(path=str(output/"stock-layout.png"),full_page=True)
            page.set_viewport_size({"width":390,"height":844})
            overflow=page.evaluate("document.documentElement.scrollWidth > window.innerWidth")
            if overflow:
                print("Mobile overflow elements:",page.evaluate("Array.from(document.querySelectorAll('body *')).filter(e=>e.getBoundingClientRect().right>window.innerWidth+1).map(e=>({tag:e.tagName,id:e.id,cls:e.className,right:e.getBoundingClientRect().right,text:(e.innerText||'').slice(0,70)})).slice(-20)"),flush=True)
            assert not overflow, "Mobile overflow"
            assert not errors, errors
            return {"stock_records":506,"storage_documents":count,"recovered_key_conflicts":501 if recover_bad_key else 0,"zero_write_replay":True,"pipeline_reuse":True,"browser_errors":errors}
        except Exception:
            print("Stock UI error:",page.locator("#notice").inner_text(),"JS:",errors,flush=True)
            if output: page.screenshot(path=str(Path(output)/"stock-failure.png"),full_page=True)
            raise
        finally: browser.close()
