# uia_probe2.py — sahi pywinauto API ke saath UIA Invoke ka asal test.
# Kaam: Calculator par NAAM se button dhoondho, Invoke karo, display padho, cursor naapho.
# Do phase: (1) Calculator aage, (2) Calculator peeche (Notepad aage).
import ctypes, subprocess, sys, time, traceback

def cursor():
    class P(ctypes.Structure):
        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]
    p = P()
    ctypes.windll.user32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y

def find_btn(win, name=None, aid=None):
    for el in win.descendants(control_type="Button"):
        info = el.element_info
        if aid and info.automation_id == aid:
            return el
        if name and info.name == name:
            return el
    return None

def read_display(win):
    for el in win.descendants():
        info = el.element_info
        if info.automation_id == "CalculatorResults":
            return info.name
        if info.name and info.name.startswith("Display is"):
            return info.name
    return None

def click_seq(win, steps):
    """steps: list of (label, name, automation_id). Har step ka raw result print."""
    for label, name, aid in steps:
        el = find_btn(win, name, aid)
        if el is None:
            print(f"  [{label}] element NAHI mila (name={name!r} aid={aid!r})")
            return False
        for mech, fn in (("uia-invoke", lambda e=el: e.invoke()),
                         ("iface-invoke", lambda e=el: e.iface_invoke.Invoke())):
            try:
                fn()
                print(f"  [{label}] {mech} OK")
                break
            except Exception as ex:
                print(f"  [{label}] {mech} FAIL: {ex!r}")
        else:
            return False
        time.sleep(0.35)
    return True

def main():
    print("sys.executable:", sys.executable)
    from pywinauto import Desktop
    import pywinauto
    print("pywinauto:", pywinauto.__version__)

    subprocess.run("start calculator:", shell=True)
    desk = Desktop(backend="uia")
    win = None
    for _ in range(12):
        try:
            wins = desk.windows(title="Calculator")
            if wins:
                win = wins[0]
                print(f"Calculator windows mili: {len(wins)} — pehli wali li.")
                break
        except Exception:
            pass
        time.sleep(1)
    if win is None:
        print("Calculator window NAHI mili — titles:", [x.window_text() for x in desk.windows()])
        return
    print("Calculator mili:", win.window_text())

    names = [(el.element_info.name, el.element_info.automation_id)
             for el in win.descendants(control_type="Button")][:30]
    print("Pehle 30 buttons (name, automation_id):")
    for n, a in names:
        print("   ", repr(n), repr(a))

    print("\n=== PHASE 1: FOREGROUND (6 x 7 = 42) ===")
    c0 = cursor()
    ok = click_seq(win, [("Six", "Six", "num6Button"),
                         ("Multiply", "Multiply by", "multiplyButton"),
                         ("Seven", "Seven", "num7Button"),
                         ("Equals", "Equals", "equalButton")])
    time.sleep(0.5)
    disp = read_display(win)
    c1 = cursor()
    d1 = ((c1[0]-c0[0])**2 + (c1[1]-c0[1])**2) ** 0.5
    print(f"PHASE1 clicks_ok={ok} DISPLAY={disp!r} CURSOR_DISP={d1:.1f}px")

    print("\n=== PHASE 2: BACKGROUND (Notepad aage, Calculator peeche; Clear -> 7) ===")
    subprocess.run("start notepad", shell=True)
    time.sleep(2)
    try:
        np = desk.window(title_re=".*Notepad.*")
        np.set_focus()
        print("Notepad foreground ho gaya; Calculator peeche hai.")
    except Exception as ex:
        print("Notepad focus FAIL:", repr(ex))
    time.sleep(0.5)
    c0 = cursor()
    ok2 = click_seq(win, [("Clear", "Clear", "clearButton"),
                          ("Seven", "Seven", "num7Button")])
    time.sleep(0.5)
    disp2 = read_display(win)
    c1 = cursor()
    d2 = ((c1[0]-c0[0])**2 + (c1[1]-c0[1])**2) ** 0.5
    print(f"PHASE2 clicks_ok={ok2} DISPLAY={disp2!r} CURSOR_DISP={d2:.1f}px")

    print("\n================ RESULT ================")
    print(f"PHASE1 (aage):   display={disp!r} disp={d1:.1f}px ok={ok}")
    print(f"PHASE2 (peeche): display={disp2!r} disp={d2:.1f}px ok={ok2}")
    print("UMMEED: PHASE1 display me 42, PHASE2 display me 7, dono disp 0.0px")

if __name__ == "__main__":
    try:
        main()
    except Exception:
        traceback.print_exc()
