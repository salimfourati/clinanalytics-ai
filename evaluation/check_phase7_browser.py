"""Test facultatif de bout en bout sur la version React compilée.

N'utilise que des résultats simulés. Pas de clé Gemini ni de base PostgreSQL.
Requiert Playwright Python et Chromium. Le port 4173 doit être libre.
"""
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from urllib.request import urlopen

from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
PORT = 4173
URL = f"http://127.0.0.1:{PORT}"


def wait_server(proc):
    for _ in range(60):
        if proc.poll() is not None:
            raise RuntimeError("Le serveur de test s'est arrêté.")
        try:
            with urlopen(URL + "/api/v1/health", timeout=.5) as result:
                if result.status == 200:
                    return
        except OSError:
            time.sleep(.25)
    raise RuntimeError("Le serveur de test n'a pas démarré.")


def run_browser():
    with sync_playwright() as p:
        options = {"headless": True}
        if os.environ.get("CHROMIUM_PATH"):
            options["executable_path"] = os.environ["CHROMIUM_PATH"]
        browser = p.chromium.launch(**options)
        page = browser.new_page(viewport={"width":1440,"height":1000},accept_downloads=True)
        errors = []
        page.on("pageerror",lambda error: errors.append(str(error)))
        page.goto(URL)
        expect(page.get_by_text("Service disponible")).to_be_visible(timeout=15000)
        expect(page.get_by_role("heading",name="Explorer les données de santé")).to_be_visible()
        screenshots = os.environ.get("CLIN_SMOKE_SCREENSHOTS")
        if screenshots:
            Path(screenshots).mkdir(parents=True,exist_ok=True)
            page.screenshot(path=str(Path(screenshots)/"welcome.png"))
        # Select the starter question (does not submit it automatically).
        page.get_by_role("button",name="Population",exact=False).click()
        box = page.get_by_role("textbox",name="Votre question clinique")
        expect(box).to_have_value("Comment se répartissent les patients par genre ?")
        page.get_by_role("button",name="Envoyer la question").click()
        expect(page.get_by_role("heading",name="Répartition des patients par genre administratif")).to_be_visible(timeout=20000)
        expect(page.locator(".plot-area .main-svg").first).to_be_visible(timeout=20000)
        assert "résultat SQL complet retourné" not in page.locator("body").inner_text()
        if screenshots:
            page.screenshot(path=str(Path(screenshots)/"analysis.png"))
        page.locator("summary").filter(has_text="Tableau des résultats").click()
        expect(page.get_by_role("cell",name="45",exact=True)).to_be_visible()
        expect(page.get_by_role("cell",name="67",exact=True)).to_be_visible()
        with page.expect_download() as downloaded:
            page.get_by_role("button",name="Exporter CSV",exact=True).click()
        with tempfile.TemporaryDirectory() as tmp:
            target=Path(tmp)/"data.csv"
            downloaded.value.save_as(target)
            text=target.read_text(encoding="utf-8-sig")
            assert '"female";"45"' in text and '"male";"67"' in text
        assert page.locator("pre").count() == 0
        assert "Traçabilité" not in page.locator("body").inner_text()
        assert "Appels LLM" not in page.locator("body").inner_text()
        expect(page.get_by_role("cell", name="Féminin", exact=True)).to_be_visible()
        expect(page.get_by_role("cell", name="Masculin", exact=True)).to_be_visible()
        page.get_by_role("button",name="Nouvelle analyse").click()
        expect(page.get_by_role("heading",name="Explorer les données de santé")).to_be_visible()
        assert page.locator(".chart-card").count()==0

        # Test an actual phase-6 statistical computation on known mock inputs.
        box.fill("Distribution des âges au 2026-12-27")
        box.press("Enter")
        expect(page.get_by_role("heading",name="Statistiques des âges")).to_be_visible(timeout=20000)
        expect(page.get_by_role("heading",name="Distribution des âges des patients")).to_be_visible()
        expect(page.locator(".plot-area .main-svg").first).to_be_visible(timeout=20000)
        assert "25,5" in page.locator(".statistics").inner_text()
        page.get_by_role("button",name="Nouvelle analyse").click()
        expect(page.get_by_role("heading",name="Explorer les données de santé")).to_be_visible()

        box.fill("supprimer")
        box.press("Enter")
        expect(page.get_by_text("Cette opération est interdite.",exact=True)).to_be_visible()
        assert page.locator(".chart-card").count()==0
        assert page.locator("table").count()==0

        # Mobile layout and functional menu; no horizontal document overflow.
        mobile=browser.new_page(viewport={"width":390,"height":844},is_mobile=True,has_touch=True)
        mobile.goto(URL)
        expect(mobile.get_by_text("Service disponible")).to_be_visible()
        assert mobile.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        if screenshots: mobile.screenshot(path=str(Path(screenshots)/"mobile.png"))
        mobile.get_by_role("button",name="Ouvrir le menu").click()
        expect(mobile.get_by_role("button",name="Nouvelle analyse")).to_be_visible()
        mobile.get_by_role("button",name="Fermer le menu",exact=True).last.click()
        assert not errors, errors
        browser.close()


def main():
    if not (ROOT/"frontend"/"dist"/"index.html").is_file():
        raise SystemExit("Compilez d'abord le frontend avec npm run build.")
    with socket.socket() as sock:
        try: sock.bind(("127.0.0.1",PORT))
        except OSError: raise SystemExit(f"Libérez le port {PORT} avant de lancer ce test.") from None
    log=tempfile.TemporaryFile()
    proc=subprocess.Popen([sys.executable,"-m","uvicorn","backend.tests.phase7_mock_app:app",
        "--host","127.0.0.1","--port",str(PORT),"--no-access-log"],cwd=ROOT,stdout=log,stderr=log)
    try:
        wait_server(proc)
        run_browser()
        print("PHASE 7 BROWSER SMOKE: PASS — desktop, charts, CSV, no trace, reset, statistics, refusal, mobile")
    finally:
        proc.terminate()
        try: proc.wait(timeout=10)
        except subprocess.TimeoutExpired: proc.kill(); proc.wait()
        log.close()


if __name__=="__main__":
    main()
