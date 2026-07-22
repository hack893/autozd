"""
Auto Billing System - Setup Wizard
===================================
Handles all install/config/reset logic in Python
to avoid CMD encoding issues.
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent


def clear():
    os.system("cls" if os.name == "nt" else "clear")


def pause():
    input("\nPress Enter to continue...")


def header(title: str):
    clear()
    print("+" + "-" * 56 + "+")
    print(f"|{title:^56}|")
    print("+" + "-" * 56 + "+")
    print()


def check_python() -> bool:
    v = sys.version_info
    if v.major < 3 or (v.major == 3 and v.minor < 8):
        print(f"  Python {v.major}.{v.minor} is too old (3.8+ required)")
        return False
    print(f"  [OK] Python {v.major}.{v.minor}.{v.micro}")
    return True


def install_deps():
    req = ROOT / "requirements.txt"
    if not req.exists():
        return True
    r = subprocess.run(
        [sys.executable, "-m", "pip", "install", "-r", str(req), "-q"],
        capture_output=True, text=True,
    )
    if r.returncode == 0:
        print("  [OK] Dependencies installed")
    else:
        print("  [WARN] pip install had warnings (continuing)")
    return True


def load_cfg():
    import yaml
    p = ROOT / "config" / "settings.yml"
    if not p.exists():
        return {}
    with open(p, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def save_cfg(cfg: dict):
    import yaml
    p = ROOT / "config" / "settings.yml"
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        yaml.dump(cfg, f, allow_unicode=True, default_flow_style=False)


def ask(question: str, default: str = "") -> str:
    if default:
        v = input(f"  {question} (Enter={default}): ").strip()
        return v if v else default
    return input(f"  {question}: ").strip()


def ask_yn(question: str, default: str = "N") -> bool:
    d = "Y" if default.upper() == "Y" else "N"
    while True:
        v = input(f"  {question} (Y/N, Enter={d}): ").strip().lower()
        if not v:
            return default.upper() == "Y"
        if v in ("y", "yes"):
            return True
        if v in ("n", "no"):
            return False


def init_db(reset=False):
    db = ROOT / "data" / "bills.db"
    cur = ROOT / "data" / "feishu_cursor.txt"
    if reset and db.exists():
        db.unlink()
        print("  [OK] Database cleared")
    if reset and cur.exists():
        cur.unlink()
    for d in ["output/drafts", "output/confirmed", "output/monthly",
              "output/quotes", "logs"]:
        (ROOT / d).mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [sys.executable, str(ROOT / "main.py"), "init-db"],
        capture_output=True, cwd=str(ROOT),
    )
    print("  [OK] Database initialized")


def fresh_install():
    header("  Fresh Install - Auto Setup  ")
    if not check_python():
        pause()
        return
    print("\n  [2/6] Installing dependencies...")
    install_deps()
    print()
    cfg = load_cfg()
    comp = cfg.setdefault("company", {})
    print("  [3/6] Company info...\n")
    comp["name"] = ask("Company/shop name", comp.get("name", "KKUV Printing"))
    comp["phone"] = ask("Phone number", comp.get("phone", "13383944411"))
    comp["address"] = ask("Address (optional)", comp.get("address", ""))
    save_cfg(cfg)
    print("  [OK] Company info saved\n")
    print("  [4/6] JPG source directory...")
    print("    Structure: sourcedir/YYYY-MM-DD/customer/process_size.jpg\n")
    v = ask("Source dir path (Enter=default ./bills)", cfg.get("paths", {}).get("bills_dir", ""))
    if v:
        cfg.setdefault("paths", {})["bills_dir"] = v
        save_cfg(cfg)
    print("  [OK] Source dir configured\n")
    print("  [5/6] Feishu notification (optional)...")
    v = ask("Feishu Webhook URL (Enter=skip)", cfg.get("feishu", {}).get("webhook_url", ""))
    if v:
        cfg.setdefault("feishu", {})["webhook_url"] = v
        save_cfg(cfg)
        print("  [OK] Feishu configured")
    else:
        print("  [SKIP] Feishu not configured")
    print()
    print("  [6/6] Database...")
    if (ROOT / "data" / "bills.db").exists():
        if ask_yn("Existing database found. Reset?", "N"):
            init_db(reset=True)
        else:
            init_db(reset=False)
    else:
        init_db(reset=False)
    header("  [OK] Installation Complete!  ")
    c = load_cfg().get("company", {})
    print(f"  Company: {c.get('name', '')}")
    print(f"  Phone: {c.get('phone', '')}\n")
    print("  Commands:")
    print(f"    {sys.executable} main.py daily         Process today's bills")
    print(f"    {sys.executable} main.py confirm       Confirm bills")
    print(f"    {sys.executable} main.py monthly       Monthly report")
    print(f"    {sys.executable} main.py quote \"...\"    Smart quoting")
    print(f"    {sys.executable} main.py ui            Web management UI")
    print()
    shortcut_prompt()


def config_only():
    header("  Config Only - Keep Existing Data  ")
    cfg = load_cfg()
    v = ask("Source dir path (Enter=keep)", "")
    if v:
        cfg.setdefault("paths", {})["bills_dir"] = v
        save_cfg(cfg)
        print("  [OK] Source dir updated")
    v = ask("Feishu Webhook URL (Enter=keep)", "")
    if v:
        cfg.setdefault("feishu", {})["webhook_url"] = v
        save_cfg(cfg)
        print("  [OK] Feishu updated")
    for d in ["output/drafts", "output/confirmed", "output/monthly",
              "output/quotes", "logs"]:
        (ROOT / d).mkdir(parents=True, exist_ok=True)
    print("  [OK] Config complete!")
    shortcut_prompt()


def reset_system():
    header("  !! Reset System - All Data Will Be Cleared  ")
    print("  This will delete: data/  output/  logs/\n")
    if not ask_yn("Type YES to confirm", ""):
        print("  Cancelled")
        pause()
        return
    print("\n  Clearing...")
    for p in [ROOT / "data" / "bills.db", ROOT / "data" / "feishu_cursor.txt"]:
        if p.exists():
            p.unlink()
            print(f"  [OK] Removed {p.name}")
    for d in [ROOT / "output", ROOT / "logs"]:
        if d.exists():
            shutil.rmtree(d)
            print(f"  [OK] Cleared {d.name}/")
    init_db(reset=False)
    print("  [OK] System reset complete!")
    pause()


def create_shortcut():
    desktop = os.path.join(os.path.expanduser("~"), "Desktop")
    sc_path = os.path.join(desktop, "AutoBilling.lnk")
    bat_path = str(ROOT / "start.bat")
    ps = (
        f"$WS = New-Object -ComObject WScript.Shell; "
        f"$SC = $WS.CreateShortcut('{sc_path}'); "
        f"$SC.TargetPath = '{bat_path}'; "
        f"$SC.WorkingDirectory = '{ROOT}'; "
        f"$SC.Description = 'Auto Billing System'; $SC.Save()"
    )
    subprocess.run(["powershell", "-Command", ps], capture_output=True)
    print("  [OK] Desktop shortcut created")


def shortcut_prompt():
    if not ask_yn("Create desktop shortcut?", "Y"):
        return
    create_shortcut()
    if ask_yn("Add to startup?", "N"):
        startup = os.path.join(
            os.environ.get("APPDATA", ""),
            r"Microsoft\Windows\Start Menu\Programs\Startup",
        )
        sc_path = os.path.join(startup, "AutoBilling.lnk")
        ps = (
            f"$WS = New-Object -ComObject WScript.Shell; "
            f"$SC = $WS.CreateShortcut('{sc_path}'); "
            f"$SC.TargetPath = '{ROOT / 'start.bat'}'; "
            f"$SC.WorkingDirectory = '{ROOT}'; "
            f"$SC.WindowStyle = 7; $SC.Save()"
        )
        subprocess.run(["powershell", "-Command", ps], capture_output=True)
        print("  [OK] Added to startup")
    if ask_yn("Create daily task (20:00 auto-scan)?", "N"):
        r = subprocess.run(
            ["schtasks", "/Create", "/SC", "DAILY", "/TN",
             "AutoBilling\\DailyBill", "/TR", f"'{ROOT / 'run_daily.bat'}'",
             "/ST", "20:00", "/F"],
            capture_output=True, text=True,
        )
        if r.returncode == 0:
            print("  [OK] Daily task created")
        else:
            print("  [!] Failed to create task (admin rights required)")


def main():
    while True:
        clear()
        print("+" + "-" * 56 + "+")
        print("|    Auto Billing System - Setup Wizard                |")
        print("|    For advertising manufacturing smart billing       |")
        print("+" + "-" * 56 + "+")
        print(f"\n  Current dir: {ROOT}\n")
        print("  +" + "-" * 50 + "+")
        print("  |  1. Fresh install (migrate to new PC)             |")
        print("  |  2. Config only (keep existing data)              |")
        print("  |  3. Reset system (delete all data)                |")
        print("  |  4. Exit                                          |")
        print("  +" + "-" * 50 + "+")
        print()
        c = input("  Enter choice [1-4]: ").strip()
        if c == "1":
            fresh_install()
        elif c == "2":
            config_only()
        elif c == "3":
            reset_system()
        elif c == "4":
            break
        else:
            print("  Invalid choice")
            pause()


if __name__ == "__main__":
    os.chdir(str(ROOT))
    try:
        main()
    except KeyboardInterrupt:
        print("\n  Cancelled")
        sys.exit(1)
    except Exception as e:
        print(f"\n  [ERROR] {e}")
        pause()
        sys.exit(1)
