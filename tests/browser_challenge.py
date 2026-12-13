#!/usr/bin/env python3
"""Real-browser exercise with synthetic QA data; never an expert review."""
import argparse
from functools import partial
import hashlib
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import tempfile
from threading import Thread
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
NOTE = 'Synthetic browser QA condition; not an external reviewer observation.'
SIZES = [('desktop', 1440, 1000), ('mobile', 390, 844), ('narrow', 320, 740)]


class QuietFiles(SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass


def exercise_view(browser, name, width, height, origin, output):
    result = {'passed': False, 'viewport': {'width': width, 'height': height}}
    context = browser.new_context(viewport={'width': width, 'height': height},
                                  is_mobile=name != 'desktop', has_touch=name != 'desktop',
                                  reduced_motion='reduce', locale='en-US', color_scheme='light',
                                  accept_downloads=True, permissions=['clipboard-read', 'clipboard-write'])
    page = context.new_page()
    errors, warnings, network_failures, requests, posts, screenshots, layouts = [], [], [], [], [], [], []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.on('console', lambda message: (errors if message.type == 'error' else warnings).append(message.text)
            if message.type in {'error', 'warning'} else None)
    page.on('response', lambda response: network_failures.append({'url': response.url, 'status': response.status})
            if response.status >= 400 else None)
    page.on('requestfailed', lambda request: network_failures.append({'url': request.url, 'failure': request.failure}))
    page.on('request', lambda request: requests.append(request.url))
    page.on('request', lambda request: posts.append(request.url) if request.method != 'GET' else None)

    def capture(stage, full=False):
        filename = f'{name}-{stage}.png'
        page.screenshot(path=str(output / filename), full_page=full)
        screenshots.append(filename)

    def layout(stage):
        dimensions = page.evaluate('() => ({width: innerWidth, scrollWidth: document.documentElement.scrollWidth})')
        assert dimensions['scrollWidth'] <= dimensions['width'] + 1, f'Overflow at {stage}: {dimensions}'
        layouts.append({'stage': stage, **dimensions})

    def begin():
        page.goto(origin + '/challenge/ar-001/', wait_until='networkidle')
        page.get_by_role('button', name='Begin inspection').click()
        expect(page.locator('#stage-inspect')).to_be_visible()
        expect(page.locator('#question-title')).to_be_focused()

    def fill_record():
        page.get_by_role('radio', name='I challenge the framing of this question', exact=True).check()
        page.locator('#question-note').fill(NOTE)
        page.locator('#question-next').click()
        page.get_by_role('radio', name='Cannot prioritize from these sources', exact=True).check()
        page.locator('#question-next').click()
        page.get_by_role('radio', name='Cross-device repeatability and uncertainty results', exact=True).check()
        page.locator('#question-note').fill(NOTE + ' Measurement fixture.')
        page.locator('#question-next').click()
        expect(page.locator('#stage-reflect')).to_be_visible()

    try:
        response = page.goto(origin + '/challenge/ar-001/', wait_until='networkidle')
        assert response and response.status == 200
        assert page.title() == 'Challenge the Evidence — AR-001 | AltisSports'
        expect(page.get_by_role('heading', level=1, name='Challenge the Evidence')).to_be_visible()
        expect(page.locator('#stage-case')).to_be_visible()
        expect(page.locator('#stage-inspect')).to_be_hidden()
        expect(page.locator('#stage-reflect')).to_be_hidden()
        layout('case')
        capture('case-top')
        capture('case-full', True)
        page.keyboard.press('Tab')
        expect(page.get_by_role('link', name='Skip to content', exact=True)).to_be_focused()
        page.keyboard.press('Enter')
        assert page.url.endswith('#main')

        page.get_by_role('button', name='Begin inspection').click()
        expect(page.locator('#question-title')).to_be_focused()
        expect(page.locator('#question-options input:checked')).to_have_count(0)
        page.locator('#question-next').click()
        expect(page.get_by_role('alert')).to_be_visible()
        expect(page.get_by_role('radio').first).to_be_focused()
        for _ in range(3):
            page.keyboard.press('ArrowDown')
        expect(page.get_by_role('radio', name='I challenge the framing of this question', exact=True)).to_be_checked()
        page.locator('#question-note').fill(NOTE)
        expect(page.locator('#live-assessment')).to_have_text('I challenge the framing of this question')
        expect(page.locator('#live-note')).to_have_text(NOTE)
        layout('inspect')
        capture('inspect')
        capture('inspect-full', True)
        page.locator('#question-next').click()
        expect(page.locator('#question-title')).to_be_focused()
        page.get_by_role('radio', name='Cannot prioritize from these sources', exact=True).check()
        page.locator('#question-back').click()
        expect(page.get_by_role('radio', name='I challenge the framing of this question', exact=True)).to_be_checked()
        expect(page.locator('#question-note')).to_have_value(NOTE)
        page.locator('#question-next').click()
        expect(page.get_by_role('radio', name='Cannot prioritize from these sources', exact=True)).to_be_checked()
        page.locator('#question-next').click()
        page.get_by_role('radio', name='Cross-device repeatability and uncertainty results', exact=True).check()
        page.locator('#question-note').fill(NOTE + ' Measurement fixture.')
        page.locator('#question-next').click()
        expect(page.locator('#reflect-heading')).to_be_focused()
        expect(page.locator('#reflection-list > li')).to_have_count(3)
        expect(page.locator('#reflection-list')).to_contain_text(NOTE)
        assert 'not a formal external review' in page.locator('.reflect-boundary').inner_text()
        layout('reflect')
        capture('reflect')
        capture('reflect-full', True)
        (output / f'{name}-reflection-aria.txt').write_text(page.locator('#stage-reflect').aria_snapshot(), encoding='utf-8')

        page.get_by_role('button', name='Copy summary', exact=True).click()
        expect(page.locator('#export-status')).to_have_text('Summary copied. It has not been submitted.')
        copied = page.evaluate('navigator.clipboard.readText()')
        assert NOTE in copied and 'No automated submission' in copied
        expect(page.locator('#manual-copy')).to_be_hidden()
        with page.expect_download() as download_info:
            page.get_by_role('button', name='Download JSON').click()
        download = download_info.value
        assert download.suggested_filename == 'altissports-ar-001-evidence-observations.json'
        destination = output / f'{name}-synthetic-download.json'
        download.save_as(str(destination))
        exported = json.loads(destination.read_text())
        assert exported['kind'] == 'exploratory_public_evidence_observation' and exported['caseId'] == 'AR-001'
        assert [row['choice'] for row in exported['observations']] == ['challenge', 'undetermined', 'repeatability']
        assert exported['observations'][0]['note'] == NOTE
        assert not {'identity', 'score', 'certification', 'ranking'} & set(exported)
        page.get_by_role('button', name='Revise responses', exact=True).click()
        expect(page.locator('#question-title')).to_be_focused()
        expect(page.get_by_role('radio', name='Cross-device repeatability and uncertainty results', exact=True)).to_be_checked()
        page.locator('#question-next').click()
        page.get_by_role('button', name='Start again', exact=True).click()
        expect(page.locator('#case-heading')).to_be_focused()
        page.get_by_role('button', name='Begin inspection').click()
        expect(page.locator('#question-options input:checked')).to_have_count(0)
        expect(page.locator('#question-note')).to_have_value('')
        assert page.evaluate('localStorage.length === 0 && sessionStorage.length === 0')

        # Controlled browser-capability failure; application code remains unchanged.
        context.add_init_script('Object.defineProperty(navigator, "clipboard", {value: undefined, configurable: true});')
        begin()
        fill_record()
        page.get_by_role('button', name='Copy summary', exact=True).click()
        expect(page.locator('#manual-copy')).to_be_visible()
        expect(page.locator('#export-status')).to_contain_text('Clipboard access is unavailable')
        manual = page.locator('#manual-record').input_value()
        assert manual == copied, 'Manual fallback differs from the normal clipboard record'
        selection = page.locator('#manual-record').evaluate('(element) => ({start: element.selectionStart, end: element.selectionEnd, length: element.value.length})')
        assert selection == {'start': 0, 'end': len(manual), 'length': len(manual)}
        layout('manual-copy')
        capture('manual-copy')
        page.reload(wait_until='networkidle')
        expect(page.locator('#stage-case')).to_be_visible()
        page.get_by_role('button', name='Begin inspection').click()
        expect(page.locator('#question-options input:checked')).to_have_count(0)
        expect(page.locator('#question-note')).to_have_value('')

        external = [url for url in requests if urlsplit(url).scheme not in {'blob', 'data'} and urlsplit(url).netloc != urlsplit(origin).netloc]
        assert not external and not posts, f'Unexpected external/submission traffic: {external}, {posts}'
        assert not errors and not network_failures, f'Console/resources failed: {errors}, {network_failures}'
        result.update(passed=True, page_identity=True, meaningful_content=True, framework_overlay=False,
                      keyboard_radio_selection=True, validation_alert_focus=True, stage_heading_focus=True,
                      back_and_revise_preserve_answers=True, clipboard_copy=True,
                      controlled_clipboard_unavailable_fallback=True, actual_json_download=True,
                      reset_and_reload_clear_responses=True, empty_storage=True,
                      accessible_reflection_tree=True, physical_screen_reader_test=False,
                      expert_review=False, export_kind=exported['kind'], submission_requests=posts)
    except Exception as error:
        result['failure'] = f'{type(error).__name__}: {error}'
        capture('failure')
    finally:
        result.update(screenshots=screenshots, layout=layouts, console_errors=errors,
                      console_warnings=warnings, resource_failures=network_failures)
        context.close()
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, default=Path(tempfile.mkdtemp(prefix='altissports-browser-')))
    output = parser.parse_args().output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    server = ThreadingHTTPServer(('127.0.0.1', 0), partial(QuietFiles, directory=str(ROOT / 'docs')))
    Thread(target=server.serve_forever, daemon=True).start()
    report = {'source_head': os.environ.get('SOURCE_HEAD'),
              'checkout_sha': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT).decode().strip(),
              'scope': 'Synthetic QA in real Chromium; not expert evidence or a physical screen-reader test.',
              'surface_sha256': {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in
                                 ['docs/challenge/ar-001/index.html', 'docs/assets/js/challenge.js',
                                  'docs/assets/css/challenge.css', 'docs/assets/css/site.css']}, 'viewports': {}}
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            report['browser'] = browser.version
            for name, width, height in SIZES:
                report['viewports'][name] = exercise_view(browser, name, width, height,
                                                       f'http://127.0.0.1:{server.server_port}', output)
            browser.close()
    finally:
        server.shutdown()
        report['passed'] = len(report['viewports']) == len(SIZES) and all(v['passed'] for v in report['viewports'].values())
        (output / 'observations.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps(report, ensure_ascii=False))
        print('Screenshots need visual review; no external review or publication is authorized by this script.')
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
