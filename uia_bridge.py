"""Windows UI Automation bridge using the installed uiautomation package."""
import os
import re
import win32api
import win32gui
import win32process
from preferences import check_app

SENSITIVE = re.compile(r"password|passcode|pin\b|secret|card|cvv|cvc|otp|token", re.I)


def _window_for(title_query):
    query = title_query.strip()
    if not query:
        raise ValueError("Specify a window title.")
    found = {}
    def collect(hwnd, _):
        if win32gui.IsWindowVisible(hwnd):
            text = win32gui.GetWindowText(hwnd)
            if text:
                found[hwnd] = text
    win32gui.EnumWindows(collect, None)
    matches = [h for h, t in found.items() if t == query]
    if not matches and len(query) >= 3:
        matches = [h for h, t in found.items() if query.casefold() in t.casefold()]
    if len(matches) != 1:
        raise ValueError("Multiple matching windows. Use a unique title." if matches else "No matching window found.")
    hwnd = matches[0]
    pid = win32process.GetWindowThreadProcessId(hwnd)[1]
    if pid == os.getpid():
        raise ValueError("Lumen keeps its own controls protected.")
    return hwnd, found[hwnd], pid


def _check_process(options, pid):
    if options.get("blocked_apps"):
        proc = win32api.OpenProcess(0x410, False, pid)
        try:
            check_app(options, win32process.GetModuleFileNameEx(proc, 0))
        finally:
            proc.Close()


def _uia():
    import uiautomation as auto
    return auto


def _iter_controls(root, limit=60):
    auto = _uia()
    want = {
        auto.ControlType.ButtonControl,
        auto.ControlType.EditControl,
        auto.ControlType.MenuItemControl,
        auto.ControlType.HyperlinkControl,
        auto.ControlType.CheckBoxControl,
        auto.ControlType.RadioButtonControl,
        auto.ControlType.ComboBoxControl,
        auto.ControlType.TabItemControl,
        auto.ControlType.ListItemControl,
    }
    found = []
    stack = [(root, 0)]
    while stack and len(found) < limit:
        ctrl, depth = stack.pop(0)
        if depth > 6:
            continue
        try:
            children = ctrl.GetChildren()
        except Exception:
            continue
        for child in children:
            if len(found) >= limit:
                break
            try:
                ctype = child.ControlType
                name = (child.Name or "").strip()
                if ctype in want and name and not child.IsPassword and not SENSITIVE.search(name):
                    found.append((child, child.ControlTypeName, name))
                stack.append((child, depth + 1))
            except Exception:
                continue
    return found


def list_controls(window_title, options, limit=40):
    hwnd, title, pid = _window_for(window_title)
    _check_process(options, pid)
    auto = _uia()
    root = auto.ControlFromHandle(hwnd)
    items = _iter_controls(root, limit=limit)
    lines = [f"{title} ({len(items)} controls)"]
    for i, (_, kind, name) in enumerate(items, 1):
        lines.append(f"{i}. [{kind}] {name}")
    return "\n".join(lines)


def _find_control(root, target_name):
    target = target_name.strip().casefold()
    items = _iter_controls(root, limit=120)
    exact = [c for c, _, n in items if n.casefold() == target]
    if len(exact) == 1:
        return exact[0], items
    partial = [c for c, _, n in items if target in n.casefold()]
    if len(partial) == 1:
        return partial[0], items
    raise ValueError("Multiple matching controls found." if (exact or partial) else f"Control not found: {target_name}")


def invoke_control(window_title, control_name, options):
    hwnd, title, pid = _window_for(window_title)
    _check_process(options, pid)
    auto = _uia()
    root = auto.ControlFromHandle(hwnd)
    ctrl, _ = _find_control(root, control_name)
    if ctrl.IsPassword or SENSITIVE.search(ctrl.Name or ""):
        raise PermissionError("Refused to interact with a sensitive control.")
    pattern = ctrl.GetInvokePattern()
    if pattern:
        pattern.Invoke()
        return f"Invoked '{ctrl.Name}' in {title}"
    toggle = ctrl.GetTogglePattern()
    if toggle:
        toggle.Toggle()
        return f"Toggled '{ctrl.Name}' in {title}"
    ctrl.Click(simulateMove=False)
    return f"Clicked '{ctrl.Name}' in {title}"


def set_control_text(window_title, control_name, value, options):
    hwnd, title, pid = _window_for(window_title)
    _check_process(options, pid)
    if SENSITIVE.search(control_name):
        raise PermissionError("Refused to enter text into a sensitive control.")
    auto = _uia()
    root = auto.ControlFromHandle(hwnd)
    ctrl, _ = _find_control(root, control_name)
    if ctrl.IsPassword or SENSITIVE.search(ctrl.Name or ""):
        raise PermissionError("Refused to enter text into a sensitive control.")
    vp = ctrl.GetValuePattern()
    if not vp:
        raise ValueError(f"Control '{ctrl.Name}' does not support direct text input.")
    vp.SetValue(value)
    return f"Updated '{ctrl.Name}' in {title}"
