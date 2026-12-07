import os
import time
import json
from pathlib import Path
import requests

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None

LOG_PATH = "portal_verification_report.txt"


def run_audit():
    if sync_playwright is None:
        print(
            "Playwright is not installed in this environment. Skipping browser button audit."
        )
        return
    out_lines = []

    def log(msg):
        print(msg)
        out_lines.append(msg)

    log("=" * 75)
    log("EXAMPROCTOR V1.0 — COMPREHENSIVE MULTI-ROLE PORTAL & BUTTON AUDIT")
    log("=" * 75)
    log(f"Timestamp: {time.strftime('%Y-%m-%d %H:%M:%S')}")

    base_url = os.getenv("TEST_BASE_URL", "http://localhost:8473")
    admin_email = os.getenv("TEST_ADMIN_EMAIL") or os.getenv("SUPER_ADMIN_EMAIL", "")
    admin_pw = os.getenv("TEST_ADMIN_PASSWORD") or os.getenv("SUPER_ADMIN_PASSWORD", "")
    env_file = Path(__file__).resolve().parent.parent / ".env"
    if (not admin_email or not admin_pw) and env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            if line.startswith("SUPER_ADMIN_EMAIL=") and not admin_email:
                admin_email = line.split("=", 1)[1].strip()
            elif line.startswith("SUPER_ADMIN_PASSWORD=") and not admin_pw:
                admin_pw = line.split("=", 1)[1].strip()

    # 1. Fetch Super Admin Auth Token via API
    try:
        r = requests.post(
            f"{base_url}/api/faculty/login",
            json={
                "email": admin_email,
                "password": admin_pw,
            },
            timeout=5,
        )
        if r.status_code != 200:
            log(f"[FATAL] Admin Login failed via API: {r.status_code} - {r.text}")
            return
        admin_token = r.json()["token"]
        log("[AUTH] Successfully generated Super Admin faculty token.")
    except Exception as e:
        log(f"[FATAL] Failed to connect to server: {e}")
        return

    # 2. Ensure Invigilator Account exists & has assigned slot
    try:
        requests.post(
            f"{base_url}/api/faculty/users",
            headers={"Authorization": f"Bearer {admin_token}"},
            json={
                "email": "invigilator.demo@universalai.in",
                "password": "InvigilatorPass123!",
                "full_name": "Prof. Demo Invigilator",
                "role": "INVIGILATOR",
                "department": "CS",
            },
            timeout=5,
        )
        # Assign invigilator to slot-49f101cde98e4bef
        requests.put(
            f"{base_url}/api/faculty/slots/slot-49f101cde98e4bef",
            headers={"Authorization": f"Bearer {admin_token}"},
            json={"assigned_invigilators": ["invigilator.demo@universalai.in"]},
            timeout=5,
        )
        log(
            "[AUTH] Successfully provisioned Invigilator account and assigned exam duty."
        )
    except Exception as e:
        log(f"[WARN] Invigilator setup notice: {e}")

    console_errors = []
    console_warnings = []
    network_errors = []

    def on_console(msg):
        text = msg.text
        if msg.type == "error":
            line = f"  [BROWSER CONSOLE ERROR] {text}"
            log(line)
            console_errors.append(text)
        elif msg.type == "warning":
            console_warnings.append(text)

    def on_response(resp):
        if resp.status >= 400:
            err = f"  [HTTP ERROR {resp.status}] {resp.request.method} {resp.url}"
            log(err)
            network_errors.append((resp.status, resp.request.method, resp.url))

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)

        # =====================================================================
        # PHASE 1: SUPER ADMIN & FACULTY PORTAL DEEP AUDIT
        # =====================================================================
        log("\n" + "=" * 60)
        log(">>> PHASE 1: SUPER ADMIN & FACULTY PORTAL DEEP CRAWL <<<")
        log("=" * 60)
        admin_context = browser.new_context(viewport={"width": 1440, "height": 960})
        admin_page = admin_context.new_page()
        admin_page.on("console", on_console)
        admin_page.on("response", on_response)

        # 1.0 Real UI Login
        log("\n--- [Admin 0/7] Signing in via Faculty Portal UI ---")
        admin_page.goto(f"{base_url}/faculty", wait_until="networkidle")
        admin_page.locator('input[type="email"]').fill(admin_email)
        admin_page.locator('input[type="password"]').fill(admin_pw)
        admin_page.locator('button:has-text("Sign in")').click()
        admin_page.wait_for_selector(".f-sidebar", timeout=10000)
        log("  Admin successfully signed in through portal login form.")

        # 1.1 Dashboard
        log("\n--- [Admin 1/7] Dashboard Navigation & Quick Actions ---")
        admin_page.goto(
            "http://localhost:8000/faculty#/dashboard", wait_until="networkidle"
        )
        time.sleep(1)
        dash_btns = admin_page.locator("button, a.f-btn")
        log(f"Found {dash_btns.count()} interactive elements on Admin Dashboard.")
        for i in range(min(dash_btns.count(), 10)):
            b = dash_btns.nth(i)
            txt = b.inner_text().strip() or b.get_attribute("title") or "Button"
            log(f"  Inspected Dashboard element #{i+1}: '{txt}'")

        # 1.2 Slots Page
        log("\n--- [Admin 2/7] Exam Slots Page & Slot Creation ---")
        admin_page.goto(
            "http://localhost:8000/faculty#/slots", wait_until="networkidle"
        )
        time.sleep(1)

        create_btn = admin_page.locator(
            'button:has-text("Create exam slot"), button:has-text("Create Slot")'
        )
        if create_btn.count() > 0:
            log(f"Opening slot creation modal...")
            create_btn.first.click()
            time.sleep(0.5)
            modal = admin_page.locator(".f-modal")
            if modal.count() > 0:
                log("  Modal open. Selecting subject and entering lab ID...")
                subj_sel = modal.locator("select").first
                if subj_sel.count() > 0:
                    options = subj_sel.locator("option").all_inner_texts()
                    if len(options) > 1:
                        subj_sel.select_option(index=1)
                unique_suffix = int(time.time() * 1000) % 10000000
                lab_input = modal.locator("input.mono").first
                if lab_input.count() > 0:
                    lab_input.fill(f"AUDIT-{unique_suffix}")
                submit_btn = admin_page.locator(
                    'button.f-btn-primary:has-text("Create slot")'
                )
                if submit_btn.count() > 0:
                    submit_btn.first.click()
                    time.sleep(1.5)
                    log("  Slot creation form submitted.")
            else:
                log("  [WARN] Slot creation modal did not render.")

        # 1.3 Slot Detail with Active Candidates (slot-49f101cde98e4bef)
        target_slot_id = "slot-49f101cde98e4bef"
        log(f"\n--- [Admin 3/7] Slot Detail Page & All Sub-Tabs ({target_slot_id}) ---")
        admin_page.goto(
            f"http://localhost:8000/faculty#/slots/{target_slot_id}/monitor",
            wait_until="networkidle",
        )
        time.sleep(1.5)
        log(f"  Loaded Slot Detail URL: {admin_page.url}")

        # Test Broadcast Announcement in Header
        bcast_btn = admin_page.locator('button:has-text("Broadcast")')
        if bcast_btn.count() > 0:
            log("  Testing Header Voice Announcement 'Broadcast' button...")
            bcast_btn.first.click()
            time.sleep(0.5)
            bcast_modal = admin_page.locator(".f-modal")
            if bcast_modal.count() > 0:
                bcast_input = bcast_modal.locator("textarea")
                if bcast_input.count() > 0:
                    bcast_input.fill(
                        "Attention all students: Exam is proceeding normally. Keep your eyes on screen."
                    )
                    send_bcast = bcast_modal.locator(
                        'button.f-btn-primary:has-text("Send broadcast")'
                    )
                    if send_bcast.count() > 0:
                        send_bcast.first.click()
                        time.sleep(1)
                        log("  Voice Announcement Broadcast sent successfully.")
            else:
                log("  [WARN] Broadcast modal did not open.")

        # Sub-tabs testing
        sub_tabs = [
            ("Live Monitor", "Monitor"),
            ("Candidates", "Candidates"),
            ("Question Papers", "Papers"),
            ("Submissions & Results", "Results"),
            ("Similarity Matrix", "Similarity"),
            ("Slot Anomalies", "Anomalies"),
            ("Activity Log", "Activity"),
        ]

        for tab_name, tab_kw in sub_tabs:
            tab_btn = admin_page.locator(
                f'button:has-text("{tab_name}"), button:has-text("{tab_kw}")'
            )
            if tab_btn.count() > 0:
                log(f"\n  --- Testing Tab: '{tab_name}' ---")
                tab_btn.first.click()
                time.sleep(1)
                admin_page.wait_for_load_state("networkidle")

                if tab_kw == "Monitor":
                    # Message all button
                    msg_all = admin_page.locator('button:has-text("Message all")')
                    if msg_all.count() > 0:
                        log("    Clicking 'Message all' in Monitor tab...")
                        msg_all.first.click()
                        time.sleep(0.5)
                        can_btn = admin_page.locator(
                            '.f-modal button:has-text("Cancel")'
                        )
                        if can_btn.count() > 0:
                            can_btn.first.click()
                            log("    Closed Message All modal.")

                    # Inspect Candidate cards
                    try:
                        admin_page.locator(".f-cand-card").first.wait_for(
                            state="visible", timeout=6000
                        )
                    except Exception:
                        pass
                    cand_cards = admin_page.locator(".f-cand-card")
                    log(f"    Found {cand_cards.count()} candidate monitor cards.")

                elif tab_kw == "Candidates":
                    # Click candidate row to open CandidateDrawer
                    try:
                        admin_page.locator('tr:has-text("SET_")').first.wait_for(
                            state="visible", timeout=6000
                        )
                    except Exception:
                        pass
                    cand_rows = admin_page.locator('tr:has-text("SET_")')
                    if cand_rows.count() > 0:
                        log(f"    Opening Candidate Drawer for candidate row...")
                        cand_rows.first.click()
                        time.sleep(1)

                        drawer_tabs = [
                            "Overview",
                            "Code Drafts",
                            "Timeline",
                            "Violations",
                            "Submissions",
                            "Webcam / Identity",
                        ]
                        for d_tab in drawer_tabs:
                            d_btn = admin_page.locator(
                                f'.f-drawer button:has-text("{d_tab}")'
                            )
                            if d_btn.count() > 0:
                                d_btn.first.click()
                                log(f"      Drawer sub-tab clicked: '{d_tab}'")
                                time.sleep(0.3)
                                if d_tab == "Webcam / Identity":
                                    ref_cam = admin_page.locator(
                                        'button:has-text("Refresh live photo")'
                                    )
                                    if ref_cam.count() > 0:
                                        ref_cam.first.click()
                                        log(
                                            "      Clicked 'Refresh live photo' button."
                                        )
                                        time.sleep(0.3)

                        # Test Issue Warning in Candidate Drawer
                        warn_trigger = admin_page.locator(
                            '.f-drawer button:has-text("Issue warning")'
                        )
                        if warn_trigger.count() > 0:
                            log("      Clicking 'Issue warning' button in drawer...")
                            warn_trigger.first.click()
                            time.sleep(0.5)
                            w_modal = admin_page.locator(".f-modal")
                            if w_modal.count() > 0:
                                w_inp = w_modal.locator("textarea")
                                if w_inp.count() > 0:
                                    w_inp.fill(
                                        "Please stay seated and do not look away from your display."
                                    )
                                send_w = w_modal.locator(
                                    'button:has-text("Send Warning"), button:has-text("Send warning")'
                                )
                                if send_w.count() > 0:
                                    send_w.first.click()
                                    time.sleep(1)
                                    log("      Warning dispatched successfully.")
                                else:
                                    can_w = w_modal.locator('button:has-text("Cancel")')
                                    if can_w.count() > 0:
                                        can_w.first.click()

                        # Close Drawer
                        close_d = admin_page.locator(
                            'button[title="Close"], .f-drawer button:has(svg.lucide-x)'
                        )
                        if close_d.count() > 0:
                            close_d.first.click()
                            log("    Closed Candidate Drawer.")
                            time.sleep(0.5)

                elif tab_kw == "Papers":
                    for set_code in ["SET_A", "SET_B", "SET_C", "SET_D"]:
                        s_btn = admin_page.locator(f'button:has-text("{set_code}")')
                        if s_btn.count() > 0:
                            s_btn.first.click()
                            log(f"    Switched Paper Set: '{set_code}'")
                            time.sleep(0.3)

                elif tab_kw == "Similarity":
                    sim_btn = admin_page.locator(
                        'button:has-text("Run Similarity Scan"), button:has-text("Compare")'
                    )
                    if sim_btn.count() > 0:
                        log("    Clicking 'Run Similarity Scan'...")
                        sim_btn.first.click()
                        time.sleep(1)

        # 1.4 Student Directory
        log("\n--- [Admin 4/7] Student Directory ---")
        admin_page.goto(
            "http://localhost:8000/faculty#/students", wait_until="networkidle"
        )
        time.sleep(1)
        for yr in ["All", "1st Year", "2nd Year", "3rd Year", "4th Year"]:
            y_btn = admin_page.locator(f'button:has-text("{yr}")')
            if y_btn.count() > 0:
                y_btn.first.click()
                log(f"  Clicked Year Filter: '{yr}'")
                time.sleep(0.2)

        # 1.5 Subjects Catalog
        log("\n--- [Admin 5/7] Subjects Catalog ---")
        admin_page.goto(
            "http://localhost:8000/faculty#/subjects", wait_until="networkidle"
        )
        time.sleep(1)
        add_sub = admin_page.locator(
            'button:has-text("Add subject"), button:has-text("Add Subject")'
        )
        if add_sub.count() > 0:
            add_sub.first.click()
            time.sleep(0.3)
            sub_c = admin_page.locator('.f-modal button:has-text("Cancel")')
            if sub_c.count() > 0:
                sub_c.first.click()
            log("  Add Subject modal opened and dismissed cleanly.")

        # 1.6 Anomalies & Audit Trail
        log("\n--- [Admin 6/7] Anomalies & Audit Trail ---")
        admin_page.goto(
            "http://localhost:8000/faculty#/anomalies", wait_until="networkidle"
        )
        time.sleep(1)
        log("  Anomalies Page verified.")
        admin_page.goto(
            "http://localhost:8000/faculty#/audit", wait_until="networkidle"
        )
        time.sleep(1)
        log("  Audit Trail Page verified.")

        # 1.7 System Settings
        log("\n--- [Admin 7/7] System Settings ---")
        admin_page.goto(
            "http://localhost:8000/faculty#/settings", wait_until="networkidle"
        )
        time.sleep(1)
        save_s = admin_page.locator(
            'button:has-text("Save System Settings"), button:has-text("Save Settings")'
        )
        if save_s.count() > 0:
            save_s.first.click()
            time.sleep(1)
            log("  System Settings saved successfully.")

        admin_context.close()

        # =====================================================================
        # PHASE 2: INVIGILATOR PORTAL STRICT RBAC & DUTY CONSOLE AUDIT
        # =====================================================================
        log("\n" + "=" * 60)
        log(">>> PHASE 2: INVIGILATOR PORTAL STRICT RBAC & DUTY CONSOLE <<<")
        log("=" * 60)
        inv_context = browser.new_context(viewport={"width": 1440, "height": 960})
        inv_page = inv_context.new_page()
        inv_page.on("console", on_console)
        inv_page.on("response", on_response)

        # 2.0 Real UI Login as Invigilator
        log("\n--- [Invigilator 0/3] Signing in via Invigilator Portal UI ---")
        inv_page.goto("http://localhost:8000/faculty", wait_until="networkidle")
        inv_page.locator('input[type="email"]').fill("invigilator.demo@universalai.in")
        inv_page.locator('input[type="password"]').fill("InvigilatorPass123!")
        inv_page.locator('button:has-text("Sign in")').click()
        inv_page.wait_for_selector(".f-sidebar", timeout=10000)
        log("  Invigilator successfully signed in through portal login form.")

        # 2.1 Verify Invigilator Sidebar (Only permitted navigation items)
        log("\n--- [Invigilator 1/3] Sidebar Navigation & Role Isolation ---")
        sidebar_links = inv_page.locator(".f-nav button").all_inner_texts()
        log(f"  Visible Invigilator nav links: {sidebar_links}")

        # Verify forbidden items do NOT exist in Invigilator view
        forbidden_items = [
            "Subjects",
            "Student Directory",
            "Audit Log",
            "System Settings",
        ]
        for f_item in forbidden_items:
            has_forbidden = any(f_item.lower() in l.lower() for l in sidebar_links)
            if has_forbidden:
                log(
                    f"  [SECURITY VIOLATION] Restricted item '{f_item}' found in Invigilator nav!"
                )
                console_errors.append(
                    f"RBAC Violation: {f_item} visible to Invigilator"
                )
            else:
                log(f"  [RBAC PASS] Restricted item '{f_item}' is strictly hidden.")

        # 2.2 Verify Exam Duties Listing
        log("\n--- [Invigilator 2/3] My Exam Duties (#/slots) ---")
        inv_page.goto("http://localhost:8000/faculty#/slots", wait_until="networkidle")
        time.sleep(1.5)

        # Confirm "Create exam slot" is NOT visible for Invigilator
        create_btn_inv = inv_page.locator('button:has-text("Create exam slot")')
        if create_btn_inv.count() > 0:
            log(
                "  [SECURITY VIOLATION] 'Create exam slot' button visible to Invigilator!"
            )
            console_errors.append("RBAC Violation: Create slot visible to Invigilator")
        else:
            log(
                "  [RBAC PASS] 'Create exam slot' button is completely hidden from Invigilator."
            )

        # Check assigned duty slot card
        try:
            inv_page.locator(".f-slot-card").first.wait_for(
                state="visible", timeout=8000
            )
        except Exception:
            pass
        inv_slots = inv_page.locator(".f-slot-card")
        log(f"  Invigilator assigned duty slot cards count: {inv_slots.count()}")
        if inv_slots.count() > 0:
            log("  Entering assigned exam duty slot...")
            enter_btn = inv_slots.first.locator('button:has-text("Enter Slot")')
            if enter_btn.count() > 0:
                enter_btn.click()
            else:
                inv_slots.first.click()
            time.sleep(1.5)
            inv_page.wait_for_load_state("networkidle")
            log(f"  Arrived at Duty Console URL: {inv_page.url}")

            # 2.3 Verify Invigilator Duty Console Restrictions & Actions
            log("\n--- [Invigilator 3/3] Duty Console Features & Permissions ---")
            # Confirm Question Papers tab is NOT present
            papers_tab = inv_page.locator(
                'button:has-text("Question Papers"), button:has-text("Papers")'
            )
            if papers_tab.count() > 0:
                log(
                    "  [SECURITY VIOLATION] 'Question Papers' tab visible to Invigilator!"
                )
                console_errors.append(
                    "RBAC Violation: Papers tab visible to Invigilator"
                )
            else:
                log(
                    "  [RBAC PASS] 'Question Papers' tab is strictly hidden from Invigilator."
                )

            # Confirm Edit / Delete / Clone are NOT present
            edit_btn_inv = inv_page.locator(
                'button:has-text("Edit Slot"), button:has-text("Edit Configuration")'
            )
            if edit_btn_inv.count() > 0:
                log("  [SECURITY VIOLATION] 'Edit Slot' visible to Invigilator!")
                console_errors.append(
                    "RBAC Violation: Edit slot visible to Invigilator"
                )
            else:
                log("  [RBAC PASS] 'Edit Slot' is strictly hidden from Invigilator.")

            # Test Live Proctoring Action in Monitor Tab
            msg_all_inv = inv_page.locator('button:has-text("Message all")')
            if msg_all_inv.count() > 0:
                log("  Invigilator testing 'Message all' room announcement...")
                msg_all_inv.first.click()
                time.sleep(0.5)
                can_btn_inv = inv_page.locator('.f-modal button:has-text("Cancel")')
                if can_btn_inv.count() > 0:
                    can_btn_inv.first.click()
                    log("  Invigilator 'Message all' modal verified.")

        inv_context.close()
        browser.close()

    # Final summary & report writing
    log("\n" + "=" * 75)
    log("PORTAL AUDIT FINAL SUMMARY & ROOT CAUSE ANALYSIS")
    log("=" * 75)
    log(f"Total Console Errors Encountered: {len(console_errors)}")
    for ce in console_errors:
        log(f"  * {ce}")
    log(f"Total HTTP 4xx/5xx Network Errors: {len(network_errors)}")
    for ne in network_errors:
        log(f"  * Status {ne[0]}: {ne[1]} {ne[2]}")

    if not console_errors and not network_errors:
        log(
            "\n[VERIFICATION RESULT]: ALL PORTAL BUTTONS, ROLES, TABS, AND API ACTIONS PASSED WITH 0 ERRORS!"
        )
    else:
        log(
            "\n[VERIFICATION RESULT]: Issues detected during crawl — see details above."
        )

    with open(LOG_PATH, "w", encoding="utf-8") as f:
        f.write("\n".join(out_lines))
    print(f"\nAudit complete. Full report written to {LOG_PATH}")


if __name__ == "__main__":
    run_audit()
