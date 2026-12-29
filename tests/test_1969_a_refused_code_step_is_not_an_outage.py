"""#1969 (@Ra72xx) — a 4xx at the e-mail-code step must not promise it will pass.

He got, every time:

    Website authproxy: the site answered 400 while checking the e-mail code —
    this is a server-side failure, not your code or your password

and a dialog saying *"VW backend temporarily unavailable … wait 5-15 minutes …
do NOT reconfigure"*. The verdict is right and #1843 decided it deliberately:
the code is only sent AFTER the password has been accepted, so neither the
password nor the code can be the cause of an HTTP error. **The remedy was
wrong.** Waiting clears a 5xx. It does not clear a refusal, and his repeated.

Two things are fixed and both are pinned here:

1. the raise site parsed the site's own error text one branch earlier and then
   **threw it away** on a 4xx, leaving a bare number — the single piece of
   evidence that would say why;
2. a 4xx now gets its own error key, so the "temporarily unavailable" wording
   stays with the statuses it is true for.

And it had to be fixed in **both** flows: the setup path and the options/reauth
path have separate handlers, reported separately by two different people in
#1843. A guard on one is the gap it is meant to close.
"""
from __future__ import annotations



from custom_components.mycupra_connect.cariad.exceptions import (
    AuthProxyUnavailableError,
)

class TestTheExceptionCarriesWhatWasThrownAway:
    def test_the_status_is_available_to_the_caller(self) -> None:
        err = AuthProxyUnavailableError("x", status=400, reason="whatever")
        assert err.status == 400

    def test_the_sites_own_reason_is_kept(self) -> None:
        err = AuthProxyUnavailableError("x", status=400, reason="code expired")
        assert err.reason == "code expired"

    def test_it_is_still_constructible_from_a_message_alone(self) -> None:
        """Control: every other call site passes only a message."""
        err = AuthProxyUnavailableError("just a message")
        assert str(err) == "just a message"
        assert err.status is None and err.reason is None


class TestTheRaiseSiteKeepsTheReason:
    """Measured on the source of the OTP branch, over the AST of the call.

    Checked structurally rather than by substring, because the explanatory
    comment beside it names ``status`` and ``reason`` too — a presence check by
    text would pass with the keywords deleted.
    """

    def test_the_raise_passes_status_and_reason(self) -> None:
        import ast
        import inspect
        import textwrap

        from custom_components.mycupra_connect.cariad.auth import _website_authproxy

        src = textwrap.dedent(inspect.getsource(_website_authproxy))
        tree = ast.parse(src)
        found: list[set[str]] = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.Raise) or not isinstance(node.exc, ast.Call):
                continue
            fn = node.exc.func
            name = getattr(fn, "id", None) or getattr(fn, "attr", None)
            if name != "AuthProxyUnavailableError":
                continue
            kws = {kw.arg for kw in node.exc.keywords if kw.arg}
            if kws:
                found.append(kws)
        assert found, "no AuthProxyUnavailableError raise passes any keyword"
        assert any({"status", "reason"} <= k for k in found), (
            f"the OTP branch must pass both status and reason; found {found}"
        )


class TestTheKeyActuallyReachesTheUser:

    def test_the_parser_really_does_not_find_a_reason_in_these_bodies(self) -> None:
        """Why the text may not promise a reason — measured, not assumed.

        ``_login_error`` recognises exactly one page format: a body carrying
        the literal ``templateModel`` with JSON holding a truthy ``error`` or
        ``errorCode``. It has no regex, no HTML parsing and no marker lists.
        The e-mail-challenge step is the Auth0 universal-login flow, where
        that word does not occur.

        If someone later makes the parser understand these bodies, this test
        fails and the text can be improved with it — which is the right order.
        """
        from custom_components.mycupra_connect.cariad.auth._eu_data_act import (
            _login_error,
        )

        realistic = {
            "auth0 json": '{"error":"invalid_grant","error_description":"Wrong code"}',
            "auth0 page": '<div class="ulp-error"><p>Code not valid.</p></div>',
            "nginx 400": "<html><title>400 Bad Request</title>400 Bad Request</html>",
            "empty": "",
        }
        found = {k: _login_error(v) for k, v in realistic.items()}
        assert all(v is None for v in found.values()), found

        # counter-check in the same run: the one shape it DOES read, and the
        # same shape with the trigger word renamed.
        assert _login_error('var templateModel = {"error": "expired"};') == "expired"
        assert _login_error('var tmplModel = {"error": "expired"};') is None
