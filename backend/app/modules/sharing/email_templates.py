"""HTML email layout matching the web app's design (frontend/src/app/globals.css).

Flat, single accent: electric blue on white, hairline grey borders, 12px card radius,
heavy tight headings, uppercase mono labels. Email clients ignore stylesheets and web
fonts unevenly, so everything is inline styles on a table layout, with Geist first in
each font stack and system fallbacks after it. Geist is also linked in <head> for the
clients that load web fonts (Apple Mail, iOS Mail); Gmail keeps the fallbacks. All text
arguments are plain text and are escaped here; callers never pass HTML.
"""
from __future__ import annotations

import base64
import html
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

# Design tokens, copied from the light theme in globals.css
BG = "#f4f6f8"  # --subtle, used as the page behind the card
SURFACE = "#ffffff"
TEXT = "#0a0b0d"
MUTED = "#787878"
BORDER = "#dde3e9"
BLUE = "#0000ff"
ON_BLUE = "#ffffff"
SANS = "Geist,-apple-system,BlinkMacSystemFont,'Segoe UI',Helvetica,Arial,sans-serif"
MONO = "'Geist Mono',ui-monospace,SFMono-Regular,Menlo,Consolas,monospace"

BRAND = "CyberShield"
# The app's shield mark (SiteNav Mark) as a 72px PNG, sent inside every email as an inline
# (CID) attachment and referenced as cid:LOGO_CID. Gmail strips inline SVG, and a hosted
# image only worked for https origins (mail clients and Gmail's image proxy can't fetch
# localhost or private hosts), which left local and staging emails with an empty blue
# square. The cell behind the image keeps that blue square when a client blocks images.
LOGO_CID = "cs-logo"
LOGO_FILE = Path(__file__).with_name("email_logo.png")
FONTS_URL = "https://fonts.googleapis.com/css2?family=Geist:wght@400;500;600&family=Geist+Mono:wght@500;600&display=swap"
TAGLINE = "Encrypted storage &amp; leak tracing"
# Long unbroken text (an email address, a file name) wraps instead of widening the card
WRAP = "overflow-wrap:anywhere;word-break:break-word"
# Phone layout, for clients that support <style> media queries (Gmail apps, Apple Mail,
# Outlook mobile). The inline styles alone already fit a phone; this tightens spacing.
MOBILE_CSS = (
    "@media only screen and (max-width:480px){"
    ".cs-outer{padding:20px 10px!important}"
    ".cs-pad{padding-left:20px!important;padding-right:20px!important}"
    ".cs-h1{font-size:22px!important}"
    ".cs-btn{display:block!important;text-align:center!important}"
    ".cs-code{font-size:26px!important;letter-spacing:0.25em!important}"
    "}"
)


@dataclass(frozen=True)
class Email:
    """Content of one email. Every field is plain text."""

    preheader: str  # inbox preview line, hidden in the body
    eyebrow: str  # small uppercase label above the heading
    heading: str
    paragraphs: list[str] = field(default_factory=list)
    code: str | None = None  # one-time code shown in a large mono box
    button: tuple[str, str] | None = None  # (label, url)
    details: list[tuple[str, str]] = field(default_factory=list)  # (label, value) rows
    note: str = ""  # muted footnote under a hairline


def _e(text: str) -> str:
    return html.escape(text, quote=True)


@cache
def logo_attachment() -> dict[str, str]:
    """The shield mark as a Resend inline attachment, matching the cid: in every email."""
    return {
        "filename": "cybershield.png",
        "content": base64.b64encode(LOGO_FILE.read_bytes()).decode("ascii"),
        "content_type": "image/png",
        "content_id": LOGO_CID,
    }


def _brand() -> str:
    logo = (f'<img src="cid:{LOGO_CID}" width="22" height="22" alt="" '
            f'style="display:block;width:22px;height:22px;border:0;border-radius:5px">')
    mark = (f'<td width="22" height="22" style="width:22px;height:22px;background:{BLUE};'
            f'border-radius:5px;font-size:0;line-height:0">{logo}</td>')
    name = (f'<td style="padding-left:10px;font:600 16px/22px {SANS};color:{TEXT};'
            f'letter-spacing:-0.01em">{BRAND}</td>')
    return f'<table role="presentation" cellpadding="0" cellspacing="0"><tr>{mark}{name}</tr></table>'


def _eyebrow(text: str) -> str:
    square = (f'<span style="display:inline-block;width:8px;height:8px;background:{BLUE};'
              f'margin-right:8px;vertical-align:1px"></span>')
    return (f'<p style="margin:0 0 14px;font:500 12px/1.4 {MONO};text-transform:uppercase;'
            f'letter-spacing:0.1em;color:{MUTED}">{square}{_e(text)}</p>')


def _heading(text: str) -> str:
    return (f'<h1 class="cs-h1" style="margin:0 0 16px;font:600 26px/1.15 {SANS};letter-spacing:-0.03em;'
            f'color:{TEXT};{WRAP}">{_e(text)}</h1>')


def _paragraph(text: str) -> str:
    return f'<p style="margin:0 0 16px;font:400 15px/1.55 {SANS};color:{TEXT};{WRAP}">{_e(text)}</p>'


def _code(code: str) -> str:
    return (f'<p class="cs-code" style="margin:4px 0 20px;padding:18px 14px;background:{BG};border:1px solid {BORDER};'
            f'border-radius:8px;text-align:center;font:600 30px/1 {MONO};letter-spacing:0.35em;'
            f'color:{TEXT}">{_e(code)}</p>')


def _button(label: str, url: str) -> str:
    link = (f'<a class="cs-btn" href="{_e(url)}" style="display:inline-block;padding:12px 20px;background:{BLUE};'
            f'color:{ON_BLUE};border-radius:8px;font:600 14px/1 {SANS};text-decoration:none">'
            f'{_e(label)}</a>')
    fallback = (f'<p style="margin:12px 0 0;font:400 12px/1.5 {SANS};color:{MUTED};word-break:break-all">'
                f'Or paste this link into your browser:<br>'
                f'<a href="{_e(url)}" style="color:{BLUE}">{_e(url)}</a></p>')
    return f'<div style="margin:8px 0 24px">{link}{fallback}</div>'


def _details(rows: list[tuple[str, str]]) -> str:
    """Label above value in each row, so a long value (an email address) gets the full width."""
    return "".join(
        f'<div style="padding:10px 0;border-top:1px solid {BORDER}">'
        f'<p style="margin:0 0 2px;font:500 12px/1.4 {MONO};text-transform:uppercase;'
        f'letter-spacing:0.1em;color:{MUTED}">{_e(label)}</p>'
        f'<p style="margin:0;font:500 14px/1.45 {SANS};color:{TEXT};{WRAP}">{_e(value)}</p></div>'
        for label, value in rows)


def _note(text: str) -> str:
    return (f'<p style="margin:16px 0 0;padding-top:16px;border-top:1px solid {BORDER};'
            f'font:400 13px/1.55 {SANS};color:{MUTED}">{_e(text)}</p>')


def _body(email: Email) -> str:
    parts = [_eyebrow(email.eyebrow), _heading(email.heading)]
    if email.code:  # straight under the heading, which leads into it
        parts.append(_code(email.code))
    parts += [_paragraph(p) for p in email.paragraphs]
    if email.button:
        parts.append(_button(*email.button))
    if email.details:
        parts.append(_details(email.details))
    if email.note:
        parts.append(_note(email.note))
    return "".join(parts)


def render(email: Email) -> str:
    """The full HTML document for `email`. Send it with logo_attachment(), which carries
    the logo the document references as cid:LOGO_CID."""
    preheader = (f'<div style="display:none;max-height:0;overflow:hidden;opacity:0">'
                 f'{_e(email.preheader)}</div>')
    card = (f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
            f'style="max-width:560px;table-layout:fixed;background:{SURFACE};border:1px solid {BORDER};border-radius:12px">'
            f'<tr><td class="cs-pad" style="padding:28px 32px 0">{_brand()}</td></tr>'
            f'<tr><td class="cs-pad" style="padding:28px 32px 32px">{_body(email)}</td></tr></table>')
    footer = (f'<p style="margin:20px 0 0;font:500 12px/1.4 {MONO};text-transform:uppercase;'
              f'letter-spacing:0.1em;color:{MUTED}">{BRAND} &middot; {TAGLINE}</p>')
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="color-scheme" content="light"><meta name="supported-color-schemes" content="light">'
        f'<title>{_e(email.heading)}</title><link rel="stylesheet" href="{FONTS_URL}">'
        f'<style>{MOBILE_CSS}</style></head>'
        f'<body style="margin:0;padding:0;background:{BG}">{preheader}'
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:{BG}">'
        f'<tr><td class="cs-outer" align="center" style="padding:40px 16px">{card}{footer}</td></tr></table>'
        '</body></html>'
    )
