from pathlib import Path
import os
import sys

from tester.backend.access import allowed_url, validate_target
from tester.backend import settings
from tester.backend.navigation_verifier import click_link

from playwright.async_api import (
    Browser,
    BrowserContext,
    Page,
    Playwright,
    async_playwright,
)

from tester.backend.models import (
    ActionResult,
    BrowserAction,
    Observation,
    RuntimeEvidence,
)


from tester.backend.settings import ARTIFACT_ROOT

ARTIFACT_DIR = ARTIFACT_ROOT


class BrowserSession:

    def __init__(self, artifact_dir: Path | None = None, target_url: str = "", local_only=False):
        self.target_url = target_url
        self.local_only = local_only
        self.proxy = None
        self.artifact_dir = Path(artifact_dir) if artifact_dir else ARTIFACT_DIR
        self.artifact_dir.mkdir(parents=True, exist_ok=True)
        self.playwright: Playwright | None = None
        self.browser: Browser | None = None
        self.context: BrowserContext | None = None
        self.page: Page | None = None

        self.step = 0

        self._evidence: list[RuntimeEvidence] = []

    async def start(self):

        self.playwright = await async_playwright().start()

        launch_options = {
            "headless": os.getenv("BROWSER_HEADLESS", "true" if settings.PRODUCTION else "false").lower() == "true",
        }
        channel = os.getenv("BROWSER_CHANNEL", "chrome" if sys.platform == "darwin" else "")
        if channel:
            launch_options["channel"] = channel
        if self.local_only:
            from tester.backend.local_network import LocalProxy
            self.proxy = LocalProxy(self.target_url)
        elif settings.PRODUCTION and settings.PUBLIC_TRIAL:
            from tester.backend.public_network import PublicProxy
            from tester.backend.access import matches_scope
            self.proxy = PublicProxy(allow_demo=matches_scope(self.target_url, settings.DEMO_URL))
        if self.proxy:
            launch_options["proxy"] = {"server": await self.proxy.start(), "bypass": "<-loopback>"}
            launch_options["args"] = ["--disable-quic", "--force-webrtc-ip-handling-policy=disable_non_proxied_udp"]
        self.browser = await self.playwright.chromium.launch(**launch_options)

        self.context = await self.browser.new_context(
            accept_downloads=False,
            service_workers="block",
            viewport={
                "width": 1440,
                "height": 900,
            }
        )

        if settings.PRODUCTION or self.local_only:
            async def guard_route(route):
                if self.permitted_url(route.request.url):
                    await route.continue_()
                else:
                    await route.abort("blockedbyclient")
            await self.context.route("**/*", guard_route)
            async def block_websocket(socket):
                await socket.close()
            await self.context.route_web_socket("**/*", block_websocket)

        self.page = await self.context.new_page()
        self.page.set_default_timeout(15000)
        self.page.set_default_navigation_timeout(30000)

        self._attach_listeners()

    def permitted_url(self, url):
        if not self.local_only:
            return allowed_url(url)
        from tester.backend.local_target import local_origin
        try:
            return local_origin(url) == local_origin(self.target_url)
        except ValueError:
            return False

    def validate_navigation(self, url):
        if self.local_only:
            if not self.permitted_url(url):
                raise ValueError("The local connector only permits the confirmed localhost origin.")
        else:
            validate_target(url)

    def _attach_listeners(self):

        assert self.page is not None

        def handle_console(message):

            if message.type != "error":
                return

            location = message.location

            source_url = (
                location.get("url")
                if location
                else None
            )

            # Ignore favicon noise.
            if (
                source_url
                and source_url.endswith("/favicon.ico")
            ):
                return

            self._evidence.append(
                RuntimeEvidence(
                    kind="console_error",
                    message=message.text,
                    url=source_url,
                )
            )

        def handle_response(response):

            if response.url.endswith("/favicon.ico"):
                return

            if response.status < 400:
                return

            self._evidence.append(
                RuntimeEvidence(
                    kind="http_error",
                    message=(
                        f"HTTP {response.status} "
                        f"for {response.request.method} "
                        f"{response.url}"
                    ),
                    url=response.url,
                    status=response.status,
                    method=response.request.method,
                )
            )

        def handle_request_failed(request):

            failure = request.failure

            self._evidence.append(
                RuntimeEvidence(
                    kind="request_failed",
                    message=str(failure),
                    url=request.url,
                    method=request.method,
                )
            )

        def handle_page_error(error):

            self._evidence.append(
                RuntimeEvidence(
                    kind="page_error",
                    message=str(error),
                    url=self.page.url,
                )
            )

        self.page.on(
            "console",
            handle_console,
        )

        self.page.on(
            "response",
            handle_response,
        )

        self.page.on(
            "requestfailed",
            handle_request_failed,
        )

        self.page.on(
            "pageerror",
            handle_page_error,
        )

    def clear_evidence(self):

        self._evidence.clear()

    async def navigate(
        self,
        url: str,
    ) -> Observation:

        assert self.page is not None

        self.validate_navigation(url)
        self.clear_evidence()

        await self.page.goto(
            url,
            wait_until="domcontentloaded",
        )

        return await self.observe()

    async def observe(self) -> Observation:

        assert self.page is not None

        self.step += 1

        snapshot = await self.page.locator(
            "body"
        ).aria_snapshot(
            mode="ai",
            depth=8,
            boxes=True,
        )
        if (settings.PUBLIC_TRIAL or self.local_only) and len(snapshot) > 30000:
            snapshot = snapshot[:30000] + "\n[Snapshot truncated to the public trial size limit.]"

        screenshot_path = (
            self.artifact_dir
            / f"step_{self.step:03d}.png"
        )

        await self.page.screenshot(
            path=str(screenshot_path),
            full_page=not (settings.PUBLIC_TRIAL or self.local_only),
        )

        # Accessibility roles alone do not distinguish a date input from text.
        # Read the constraints the browser actually enforces, without changing it.
        form_controls = await self.page.locator("input, textarea, select").evaluate_all("""
            elements => elements.filter(el => el.getClientRects().length && el.type !== 'hidden')
                .slice(0, 60).map(el => ({
                    label: el.getAttribute('aria-label') ||
                        [...(el.labels || [])].map(label => label.textContent.trim()).join(' '),
                    name: el.name || el.id,
                    type: el.type || el.tagName.toLowerCase(),
                    required: el.required,
                    disabled: el.disabled,
                    readOnly: !!el.readOnly,
                    min: el.getAttribute('min'),
                    max: el.getAttribute('max'),
                    step: el.getAttribute('step'),
                    minLength: el.getAttribute('minlength'),
                    maxLength: el.getAttribute('maxlength'),
                    pattern: el.getAttribute('pattern'),
                    placeholder: el.getAttribute('placeholder'),
                    options: el.tagName === 'SELECT'
                        ? [...el.options].slice(0, 100).map(option => ({label: option.label, disabled: option.disabled}))
                        : []
                }))
        """)

        return Observation(
            step=self.step,
            url=self.page.url,
            title=(await self.page.title())[:1000],
            aria_snapshot=snapshot,
            screenshot_path=str(
                screenshot_path
            ),
            evidence=[item.model_copy(update={"message": item.message[:2000]}) for item in self._evidence[:100]],
            form_controls=form_controls,
        )

    async def execute(
        self,
        action: BrowserAction,
    ) -> ActionResult:

        assert self.page is not None

        self.clear_evidence()

        try:

            if action.action == "click":

                if not action.target:
                    raise ValueError(
                        "click requires a target"
                    )

                locator = self.page.get_by_role(
                    action.target.role,
                    name=action.target.name,
                    exact=True,
                )

                if action.target.role == "link":
                    verified = await click_link(self, action, locator)
                    if verified is not None:
                        return verified
                await locator.click()

            elif action.action == "fill":

                if not action.target:
                    raise ValueError(
                        "fill requires a target"
                    )

                if action.value is None:
                    raise ValueError(
                        "fill requires a value"
                    )

                locator = self.page.get_by_role(
                    action.target.role,
                    name=action.target.name,
                    exact=True,
                )

                await locator.fill(
                    action.value
                )

            elif action.action == "select":

                if action.target is None:
                    raise ValueError(
                        "Select action requires a target."
                    )

                if action.value is None:
                    raise ValueError(
                        "Select action requires a value."
                    )

                locator = self.page.get_by_role(
                    action.target.role,
                    name=action.target.name,
                )

                await locator.select_option(
                    label=action.value
                )

            elif action.action == "press":

                if not action.target:
                    raise ValueError(
                        "press requires a target"
                    )

                if not action.key:
                    raise ValueError(
                        "press requires a key"
                    )

                locator = self.page.get_by_role(
                    action.target.role,
                    name=action.target.name,
                    exact=True,
                )

                await locator.press(
                    action.key
                )

            elif action.action == "navigate":

                if not action.url:
                    raise ValueError(
                        "navigate requires a URL"
                    )

                self.validate_navigation(action.url)
                await self.page.goto(
                    action.url,
                    wait_until="domcontentloaded",
                )

            elif action.action == "stop":

                return ActionResult(
                    success=True,
                    action=action,
                )

            else:

                raise ValueError(
                    f"Unsupported action: "
                    f"{action.action}"
                )

            # Give the page a short time to settle.
            await self.page.wait_for_timeout(
                400
            )

            return ActionResult(
                success=True,
                action=action,
            )

        except Exception as exc:

            return ActionResult(
                success=False,
                action=action,
                error=str(exc),
            )

    async def close(self):

        if self.browser:
            await self.browser.close()

        if self.playwright:
            await self.playwright.stop()
        if self.proxy:
            await self.proxy.close()
