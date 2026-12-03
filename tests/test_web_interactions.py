"""Shared interaction contracts and repeatable action sequences; only isolated fixtures, never model calls."""
from __future__ import annotations

import json
import random

import pytest

from browser_ui import click, key, review_screenshots
import test_web_e2e as e2e
import test_workbench as wb
from test_web_workbench import start

chrome_page = e2e.chrome_page
client = wb.client


@pytest.fixture()
def ui(client, chrome_page):
    sid = wb.create(client)
    start(chrome_page, client, sid)
    chrome_page.set_viewport(1440, 900)
    click(chrome_page, "#input")
    chrome_page.call("Input.insertText", {"text": "Keep this unsent draft"})
    yield chrome_page
    assert client.hub.controller(sid).agent.meta["model_calls"] == 0
    assert chrome_page.eval("input.value") == "Keep this unsent draft"
    assert not chrome_page.exceptions


@pytest.mark.parametrize("trigger", ["#more", ".workspace-menu", "#model"])
def test_menu_pointer_and_escape_contract(ui, trigger):
    for attempt in range(2):
        click(ui, trigger)
        ui.wait_for("Boolean(document.querySelector('.pop'))")
        assert ui.eval("document.querySelectorAll('.pop').length") == 1
        assert ui.eval(f"document.querySelector({json.dumps(trigger)}).getAttribute('aria-expanded')") == "true"
        if attempt == 0:
            review_screenshots(ui, f"menu-{trigger.lstrip('#.')}")
        click(ui, trigger)
        assert ui.eval("!document.querySelector('.pop')")
    click(ui, trigger)
    key(ui, "Escape")
    assert ui.eval("!document.querySelector('.pop')")
    assert ui.eval(f"document.activeElement === document.querySelector({json.dumps(trigger)})")
    click(ui, trigger)
    click(ui, "#input")
    assert ui.eval("!document.querySelector('.pop') && document.activeElement === input")


@pytest.mark.parametrize("trigger", ["#more", ".workspace-menu"])
def test_tab_leaves_menu_instead_of_leaving_a_stale_popup(ui, trigger):
    for modifiers in (0, 8):
        click(ui, trigger)
        ui.wait_for("document.activeElement.matches('.pop')")
        key(ui, "ArrowDown")
        key(ui, "Tab", modifiers)
        assert ui.eval("!document.querySelector('.pop')")
        assert ui.eval("document.activeElement !== document.body && document.activeElement.checkVisibility()")
        assert ui.eval(f"document.querySelector({json.dumps(trigger)}).getAttribute('aria-expanded')") == "false"


def test_menu_keyboard_navigation_does_not_type_into_the_draft(ui):
    click(ui, ".workspace-menu")
    ui.wait_for("document.activeElement.matches('.pop')")
    key(ui, "f")
    assert ui.eval("document.activeElement.matches('.pop [role=menuitem]')")
    assert ui.eval("document.activeElement.textContent") == "Files"
    key(ui, "End")
    assert ui.eval("document.activeElement.querySelector('.menu-label').textContent") == "Project scripts…"
    key(ui, "Home")
    assert ui.eval("document.activeElement.textContent") == "Files"
    key(ui, "ArrowUp")
    key(ui, "Enter")
    ui.wait_for("Boolean(document.querySelector('.workspace-scripts'))")
    key(ui, "Escape")
    assert ui.eval("!document.querySelector('.pop') && document.activeElement.matches('.workspace-menu')")


def test_model_picker_closes_when_keyboard_focus_moves_outside(ui):
    click(ui, "#model")
    ui.wait_for("document.activeElement.matches('.pop.models input')")
    key(ui, "Tab", 8)
    assert ui.eval("!document.querySelector('.pop')")
    assert ui.eval("document.activeElement !== document.body && document.activeElement.checkVisibility()")


@pytest.mark.parametrize("trigger", ["#more", ".workspace-menu", "#model"])
def test_resize_dismisses_popups_anchored_to_the_old_layout(ui, trigger):
    click(ui, trigger)
    ui.wait_for("Boolean(document.querySelector('.pop'))")
    ui.set_viewport(390, 600)
    ui.wait_for("!document.querySelector('.pop')")
    click(ui, trigger)
    assert ui.eval("(() => {const r = document.querySelector('.pop').getBoundingClientRect(); "
                   "return r.left >= 0 && r.top >= 0 && r.right <= innerWidth && r.bottom <= innerHeight})()")
    review_screenshots(ui, f"narrow-menu-{trigger.lstrip('#.')}")


def test_opening_a_dialog_with_a_shortcut_dismisses_the_previous_menu(ui):
    for shortcut, box in [("k", ".palette"), (",", ".settings")]:
        click(ui, ".workspace-menu")
        ui.wait_for("document.activeElement.matches('.pop')")
        key(ui, shortcut, 2)
        ui.wait_for(f"Boolean(document.querySelector('dialog{box}[open]'))")
        assert ui.eval("!document.querySelector('.pop')")
        assert ui.eval("document.querySelector('.workspace-menu').getAttribute('aria-expanded')") == "false"
        review_screenshots(ui, f"dialog-{box.lstrip('.')}")
        key(ui, "Escape")
        ui.wait_for("!dialog.open")
        assert ui.eval("!document.querySelector('.pop')")


def test_escape_in_search_only_closes_search_and_never_interrupts_the_turn(ui):
    click(ui, ".panel-toggle")
    ui.wait_for("!$('drawer').hidden")
    click(ui, "#quick")
    ui.wait_for("document.activeElement.matches('.palette-search')")
    key(ui, "Escape")
    assert ui.eval("!dialog.open && !$('drawer').hidden")
    ui.eval("closeDrawer(); view.state.busy = true; view.state.stopping = false; "
            "window.interrupts = 0; window.originalApi = api; "
            "api = (url, body) => url.endsWith('/interrupt') "
            "? (interrupts++, Promise.resolve({})) : originalApi(url, body)")
    click(ui, "#quick")
    ui.wait_for("document.activeElement.matches('.palette-search')")
    key(ui, "Escape")
    assert ui.eval("!dialog.open && interrupts === 0 && !view.state.stopping")
    ui.eval("api = originalApi; view.state.busy = false")


def test_side_panel_keeps_keyboard_focus_after_switching_and_closing(ui):
    click(ui, ".panel-toggle")
    ui.wait_for("!$('drawer').hidden")
    click(ui, ".drawer-tabs button:nth-child(2)")
    ui.wait_for("Boolean(document.querySelector('.workbench[data-section=files]'))")
    assert ui.eval("document.activeElement.matches('.drawer-tabs button')")
    assert ui.eval("document.activeElement.textContent") == "Files"
    click(ui, "#drawer-close")
    assert ui.eval("$('drawer').hidden && document.activeElement.matches('.panel-toggle')")


def test_seeded_pointer_sequences_keep_one_popup_and_preserve_the_draft(ui):
    triggers = ["#more", ".workspace-menu", "#model"]
    rng = random.Random(20261127)
    menu, panel = None, False
    actions = triggers * 2 + [rng.choice(triggers + ["outside", "escape", "panel"]) for _ in range(36)]
    for step, action in enumerate(actions):
        ui.eval(f"applyTheme({json.dumps('dark' if step % 2 else 'light')})")
        if action in triggers:
            click(ui, action)
            menu = None if menu == action else action
        elif action == "outside":
            click(ui, "#input")
            menu = None
        elif action == "escape":
            key(ui, "Escape")
            if menu:
                menu = None
            else:
                panel = False
        else:
            click(ui, ".panel-toggle")
            menu, panel = None, not panel
        assert ui.eval("document.querySelectorAll('.pop').length") == int(menu is not None), (step, action)
        assert ui.eval("!$('drawer').hidden") == panel, (step, action)
        expanded = ui.eval("[...document.querySelectorAll('[aria-expanded=true]')]"
                           ".filter(n => n.matches('#more, .workspace-menu, #model')).length")
        assert expanded == int(menu is not None), (step, action)
