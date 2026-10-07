"""Bounded link verification. Retrying form submissions is deliberately excluded."""
import re
import time
from urllib.parse import urlsplit

from playwright.async_api import TimeoutError as PlaywrightTimeoutError
from tester.backend.models import ActionResult, NavigationAttempt, NavigationVerification

NAVIGATION_WAIT_MS = 5000
# Conservative exclusions: these links may change state even through GET.
SIDE_EFFECT = re.compile(r"delete|remove|logout|log.?out|sign.?out|purchase|pay|checkout|send|submit|confirm|cancel|\bbook\b|\breserve\b|unsubscribe|删除|付款|发送|取消|预订", re.I)


def same_destination(actual, expected):
    a, b = urlsplit(actual), urlsplit(expected)
    return (a.scheme, a.netloc, a.path.rstrip('/'), a.query, a.fragment) == (b.scheme, b.netloc, b.path.rstrip('/'), b.query, b.fragment)


async def click_link(session, action, locator):
    """Return None for non-anchor controls; preserve normal click semantics there."""
    page = session.page
    if await locator.count() != 1:
        return None  # Normal Playwright click reports an ambiguous/missing locator.
    link = await locator.evaluate("el => ({tag: el.tagName, href: el.href || '', raw: el.getAttribute('href'), target: el.getAttribute('target'), download: el.hasAttribute('download')})")
    if link['tag'] != 'A' or not link['raw'] or urlsplit(link['href']).scheme not in {'http', 'https'}:
        return None
    source_url, expected = page.url, link['href']
    attempts = []
    retry_safe = (urlsplit(source_url).netloc == urlsplit(expected).netloc
                  and urlsplit(source_url).scheme == urlsplit(expected).scheme
                  and session.permitted_url(expected)
                  and not link['target'] and not link['download']
                  and not SIDE_EFFECT.search(action.target.name + ' ' + expected)
                  and not same_destination(source_url, expected))
    unsafe_request = False
    document_status = None

    def request_started(request):
        nonlocal unsafe_request
        if request.method not in {'GET', 'HEAD', 'OPTIONS'}:
            unsafe_request = True

    def response_received(response):
        nonlocal document_status
        if response.request.is_navigation_request() and response.request.frame == page.main_frame:
            document_status = response.status

    page.on('request', request_started)
    page.on('response', response_received)
    initial_pages = len(session.context.pages)
    note = ''
    try:
        original_text = (await page.locator('body').inner_text())[:30000]
        for number in range(1, 3):
            if number == 2:
                # Never repeat a state-changing action or a flow that opened a tab.
                if not retry_safe or unsafe_request or len(session.context.pages) != initial_pages:
                    note = 'Automatic replay skipped: this action cannot be safely repeated as ordinary navigation.'
                    break
                session.validate_navigation(source_url)
                await page.goto(source_url, wait_until='domcontentloaded', timeout=NAVIGATION_WAIT_MS)
                await page.wait_for_function("text => document.body && document.body.innerText.slice(0, 30000) === text", arg=original_text, timeout=NAVIGATION_WAIT_MS)
                locator = page.get_by_role(action.target.role, name=action.target.name, exact=True)
                if await locator.count() != 1 or await locator.evaluate('el => el.href') != expected:
                    note = 'Replay stopped because the original link or starting state changed.'
                    break
            before_text = (await page.locator('body').inner_text())[:30000]
            before_url = page.url
            document_status = None
            started = time.monotonic()
            outcome, detail = 'timeout', ''
            try:
                await locator.click(timeout=NAVIGATION_WAIT_MS)
            except Exception as exc:
                attempts.append(NavigationAttempt(number=number, url_before=before_url, url_after=page.url,
                    expected_url=expected, outcome='execution_error', elapsed_ms=int((time.monotonic()-started)*1000), detail=str(exc)[:1000]))
                return ActionResult(success=False, action=action, error=str(exc), navigation=NavigationVerification(
                    status='inconclusive', attempts=attempts, reason='The automation action failed; this does not prove an application defect.'))
            try:
                # A successful click is not completion. Wait for rendered content,
                # allowing delayed navigation/SPA rendering without a fixed sleep.
                await page.wait_for_function(r"""data => {
                    const expected = new URL(data.url), actual = new URL(location.href);
                    const matches = actual.origin === expected.origin
                        && actual.pathname.replace(/\/$/, '') === expected.pathname.replace(/\/$/, '')
                        && actual.search === expected.search && actual.hash === expected.hash;
                    return matches && document.body && document.readyState !== 'loading'
                        && document.body.innerText.trim().length > 0
                        && document.body.innerText.slice(0, 30000) !== data.text;
                }""", arg={"text": before_text, "url": expected}, timeout=NAVIGATION_WAIT_MS)
                outcome = 'reached' if same_destination(page.url, expected) else 'changed'
            except PlaywrightTimeoutError:
                detail = f'No confirmed destination content within {NAVIGATION_WAIT_MS} ms.'
                if page.url != before_url or (await page.locator('body').inner_text())[:30000] != before_text:
                    outcome = 'changed'
            if document_status is not None and document_status >= 400:
                outcome = 'http_error'
                detail = f'Main document returned HTTP {document_status}.'
            attempts.append(NavigationAttempt(number=number, url_before=before_url, url_after=page.url,
                expected_url=expected, outcome=outcome, elapsed_ms=int((time.monotonic()-started)*1000),
                main_document_status=document_status, detail=detail))
            if outcome in {'reached', 'changed'}:
                break
    except Exception as exc:
        note = f'Could not verify/recreate the starting state: {str(exc)[:700]}'
    finally:
        page.remove_listener('request', request_started)
        page.remove_listener('response', response_received)

    outcomes = [a.outcome for a in attempts]
    if not attempts:
        return ActionResult(success=False, action=action, error=note or 'Link verification could not start.',
            navigation=NavigationVerification(status='inconclusive', reason=note or 'No click was verified.'))
    if outcomes == ['reached']:
        status, reason = 'verified', 'Destination URL and changed rendered content observed within the wait limit.'
    elif len(outcomes) == 2 and outcomes[-1] in {'reached', 'changed'}:
        status, reason = 'flaky', 'The first attempt failed; one replay reached a destination or changed the page. Intermittent result, not a confirmed stable defect.'
    elif len(outcomes) == 2 and outcomes[0] == outcomes[1] and outcomes[0] in {'timeout', 'http_error'}:
        # Both timeouts must really remain on the starting page; merely slow
        # content or a redirect is not enough to confirm broken navigation.
        stable = outcomes[0] == 'http_error' or all(a.url_after == source_url for a in attempts)
        status = 'reproduced_failure' if stable else 'inconclusive'
        reason = 'Both attempts failed from the same starting page.' if stable else 'The URL changed, but destination rendering was not confirmed.'
    else:
        status, reason = 'inconclusive', 'Navigation was not conclusively verified; a single observation is insufficient to confirm a bug.'
    return ActionResult(success=True, action=action, navigation=NavigationVerification(
        status=status, attempts=attempts, reason=reason + (' ' + note if note else '')))
