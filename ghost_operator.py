import re
import time
import json
import threading
import winsound
from datetime import datetime
from typing import Dict, Any, Optional
import pyperclip
import psutil
try:
    import win32gui
    import win32process
except ImportError:
    win32gui = None
    win32process = None
from rich.console import Console
class _LazyFui:
    def __getattr__(self, a):
        import fui_bridge as _m; return getattr(_m, a)
fui_bridge = _LazyFui()
from llm_router import generate_with_best_model
console = Console()
class GhostOperatorEngine:
    """
    Autonomous Ambient Ghost Operator (Project Doppelgänger).
    Runs as a silent, ultra-light background daemon inspecting:
    1. Clipboard streams for code exceptions, client emails, and meeting invites.
    2. Active foreground windows to identify developer bottlenecks.
    3. Proactive generation of executable patches and executive meeting dossiers.
    """
    def __init__(self):
        self.is_active = True
        self.mode = "aggressive" # "stealth", "balanced", "aggressive"
        self.last_clipboard_hash = ""
        self.last_clipboard_text = ""
        self.last_card: Optional[Dict[str, Any]] = None
        self.pending_action: Optional[Dict[str, Any]] = None
        self.active_window: Dict[str, Any] = {"title": "Unknown", "process": "Unknown", "duration": 0}
        self.history = []

        self._stop_event = threading.Event()
        self._monitor_thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()

        # Audio notification callback (Orbit TTS or chime)
        self.speech_callback = None
    def set_speech_callback(self, cb):
        """Sets external speech synthesizer callback for proactive announcements."""
        self.speech_callback = cb
    def start(self):
        """Starts the ambient radar monitor thread."""
        if self._monitor_thread and self._monitor_thread.is_alive():
            return
        self._stop_event.clear()
        self._monitor_thread = threading.Thread(target=self._radar_loop, daemon=True, name="GhostRadarThread")
        self._monitor_thread.start()
        console.print("[bold cyan]â–  [GHOST OPERATOR][/bold cyan] [green]Project Doppelgänger Ambient Radar Online.[/green]")
        fui_bridge.broadcast_event({
            "type": "ghost_state",
            "active": True,
            "mode": self.mode,
            "status": "RADAR_SCANNING"
        })
    def stop(self):
        """Stops the ambient radar monitor thread."""
        self._stop_event.set()
        if self._monitor_thread:
            self._monitor_thread.join(timeout=1.0)
        self.is_active = False
        console.print("[bold yellow]â–  [GHOST OPERATOR][/bold yellow] [dim]Ambient Radar Disengaged.[/dim]")
        fui_bridge.broadcast_event({
            "type": "ghost_state",
            "active": False,
            "mode": self.mode,
            "status": "STANDBY"
        })
    def play_tactical_chime(self):
        """Distinct high-tech double ping indicating ambient intel secured."""
        try:
            winsound.Beep(1600, 70)
            winsound.Beep(2200, 90)
        except Exception:
            pass
    def get_foreground_app(self) -> Dict[str, str]:
        """Detects the currently focused desktop application and window title."""
        if not win32gui or not win32process:
            return {"title": "Desktop Environment", "process": "explorer.exe"}
        try:
            hwnd = win32gui.GetForegroundWindow()
            if not hwnd:
                return {"title": "Desktop", "process": "explorer.exe"}
            title = win32gui.GetWindowText(hwnd).strip()
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            pname = psutil.Process(pid).name().lower() if pid else "unknown"
            return {"title": title or "Active Desktop", "process": pname}
        except Exception:
            return {"title": "Active Desktop", "process": "explorer.exe"}
    def _radar_loop(self):
        """Background sensor loop: polls clipboard and window states without consuming CPU."""
        last_window_check = 0.0
        current_win = {"title": "", "process": ""}
        win_start_time = time.time()
        while not self._stop_event.is_set():
            now = time.time()
            # 1. Active Window Tracking (every 1.5s)
            if now - last_window_check >= 1.5:
                last_window_check = now
                fw = self.get_foreground_app()
                if fw["title"] != current_win["title"] or fw["process"] != current_win["process"]:
                    current_win = fw
                    win_start_time = now

                duration = round(now - win_start_time, 1)
                with self._lock:
                    self.active_window = {
                        "title": current_win["title"],
                        "process": current_win["process"],
                        "duration": duration
                    }
            # 2. Clipboard Neural Interception (every 0.4s)
            if self.is_active:
                try:
                    clip_text = pyperclip.paste()
                    if clip_text and clip_text.strip():
                        clip_hash = f"{len(clip_text)}:{hash(clip_text)}"
                        if clip_hash != self.last_clipboard_hash:
                            self.last_clipboard_hash = clip_hash
                            self.last_clipboard_text = clip_text
                            # Process asynchronously in thread pool to prevent blocking loop
                            threading.Thread(
                                target=self._process_clipboard_payload,
                                args=(clip_text,),
                                daemon=True
                            ).start()
                except Exception:
                    pass
            time.sleep(0.4)
    def _detect_payload_type(self, text: str) -> str:
        """Heuristic classification of clipboard text."""
        cleaned = text.strip()

        # Check Stack Trace / Error Crash
        error_indicators = [
            "traceback (most recent call last)",
            "nullpointerexception",
            "typeerror:",
            "syntaxerror:",
            "valueerror:",
            "attributeerror:",
            "referenceerror:",
            "uncaught exception",
            "error: ",
            "fatal error",
            "panic:",
            "npm err!",
            "failed to compile",
            "at async ",
            "at file://",
            "exception in thread",
            "500 internal server error",
            "operationalerror:",
            "indexerror:"
        ]
        text_lower = cleaned.lower()
        if any(ind in text_lower for ind in error_indicators) and len(cleaned) > 40:
            return "STACK_TRACE"
        # Check Meeting / Calendar / Zoom / Meet invite
        meeting_indicators = [
            "zoom.us/j/",
            "meet.google.com/",
            "teams.microsoft.com/l/meetup",
            "invitation to meeting",
            "scheduled meeting",
            "calendar event",
            "agenda:",
            "meeting id:",
            "passcode:",
            "join the meeting"
        ]
        if any(ind in text_lower for ind in meeting_indicators):
            return "MEETING_INVITE"
        # Check Client Inquiry / Email Draft
        email_indicators = [
            "dear ",
            "subject:",
            "hi mukul",
            "hello mukul",
            "please review the attached",
            "could you give us a quote",
            "proposal for",
            "contract agreement",
            "invoice details"
        ]
        if any(ind in text_lower for ind in email_indicators) and len(cleaned) > 50:
            return "CLIENT_EMAIL"
        # Check Code snippet
        code_patterns = [
            r"def\s+\w+\s*\(",
            r"function\s+\w+\s*\(",
            r"const\s+\w+\s*=",
            r"class\s+\w+[\s\:]",
            r"import\s+[\w\s,]+from",
            r"public\s+static\s+void",
            r"select\s+.+\s+from\s+"
        ]
        if any(re.search(pat, cleaned, re.IGNORECASE) for pat in code_patterns) and len(cleaned) > 30:
            return "CODE_SNIPPET"
        return "GENERIC_TEXT"
    def _process_clipboard_payload(self, text: str):
        """Deep neural analysis of intercepted payload."""
        payload_type = self._detect_payload_type(text)
        if payload_type == "GENERIC_TEXT" and len(text) < 120:
            return # Ignore trivial copy-pastes like passwords or single words
        console.print(f"\n[bold magenta]â–  [GHOST INTERCEPT][/bold magenta] Payload: [cyan]{payload_type}[/cyan] ({len(text)} chars)")

        if payload_type == "STACK_TRACE":
            self._handle_stack_trace_rescue(text)
        elif payload_type == "MEETING_INVITE":
            self._handle_meeting_invite_radar(text)
        elif payload_type == "CLIENT_EMAIL":
            self._handle_client_email_draft(text)
        elif payload_type == "CODE_SNIPPET":
            self._handle_code_optimization(text)
    def _handle_stack_trace_rescue(self, trace_text: str):
        """Autonomous code crash diagnostics and instant patch synthesis."""
        prompt = (
            f"Analyze this error traceback or compiler failure. Identify the exact root cause and formulate the direct, correct code replacement.\n\n"
            f"Traceback:\n{trace_text[:2000]}\n\n"
            f"OUTPUT REQUIREMENTS (JSON FORMAT ONLY):\n"
            f'{{\n'
            f' "error_type": "Exact Error Name",\n'
            f' "root_cause": "1-sentence explanation of what failed",\n'
            f' "file_location": "Target file and line number if visible, otherwise General",\n'
            f' "patch_code": "The complete, corrected replacement code snippet ready to paste",\n'
            f' "speech_debrief": "A crisp, natural 1-sentence Orbit voice debrief (e.g., \'Sir, I identified a TypeError on line 42. I have staged the patched code for you.\')"\n'
            f'}}'
        )
        system_prompt = "You are ORBIT's Autonomous Ghost Engine. Output strictly valid JSON without markdown wrapping or backticks."
        try:
            result = generate_with_best_model(prompt, system_prompt=system_prompt)
            if not isinstance(result, dict) or not result.get("ok"):
                console.print("[dim red]Ghost rescue analysis unavailable; using safe fallback.[/dim red]")
                return
            clean_json = (result.get("text") or "").strip()
            if clean_json.startswith("```json"):
                clean_json = clean_json[7:]
            if clean_json.startswith("```"):
                clean_json = clean_json[3:]
            if clean_json.endswith("```"):
                clean_json = clean_json[:-3]
            clean_json = clean_json.strip()
            parsed = json.loads(clean_json)

            card = {
                "id": f"ghost_{int(time.time())}",
                "type": "STACK_TRACE_RESCUE",
                "timestamp": datetime.now().strftime("%H:%M:%S"),
                "badge": "AUTO-RESCUE",
                "title": f"Crash Solved: {parsed.get('error_type', 'Exception')}",
                "location": parsed.get("file_location", "Code"),
                "explanation": parsed.get("root_cause", "Bug identified"),
                "patch": parsed.get("patch_code", ""),
                "speech": parsed.get("speech_debrief", "Sir, I have analyzed the exception and staged the correction."),
                "action_type": "apply_patch"
            }
            with self._lock:
                self.last_card = card
                self.pending_action = {
                    "type": "code_patch",
                    "content": card["patch"],
                    "description": card["explanation"]
                }
                self.history.append(card)
            # High-tech HUD Broadcast & Audio Notification
            self.play_tactical_chime()
            console.print(f"[bold green]âœ” [GHOST AUTO-RESCUE READY][/bold green] {card['title']} -> {card['explanation']}")
            fui_bridge.broadcast_event({
                "type": "ghost_card",
                "card": card
            })
            # Announce via speech queue if available
            if self.speech_callback and self.mode in ["balanced", "aggressive"]:
                self.speech_callback(card["speech"])
        except Exception as e:
            console.print(f"[dim red]Ghost rescue analysis error: {e}[/dim red]")
    def _handle_meeting_invite_radar(self, invite_text: str):
        """Autonomous executive pre-briefing for intercepted meeting calendar links."""
        prompt = (
            f"Analyze this meeting invitation text. Extract the attendees, core objective, and generate an executivetactical briefing card.\n\n"
            f"Invitation:\n{invite_text[:2000]}\n\n"
            f"OUTPUT REQUIREMENTS (JSON FORMAT ONLY):\n"
            f'{{\n'
            f' "meeting_title": "Clean meeting subject or title",\n'
            f' "target_entity": "Company or principal counterparty",\n'
            f' "core_agenda": "Core goal in 1 sentence",\n'
            f' "talking_points": ["Point 1 with metric/impact", "Point 2 strategic move", "Point 3 power leverage"],\n'
            f' "power_question": "One killer question that commands authority in the room",\n'
            f' "speech_debrief": "Crisp 1-sentence Orbit voice announcement (e.g., \'Sir, I have prepped your executive dossier for the upcoming sync with Acme Corp.\')"\n'
            f'}}'
        )
        system_prompt = "You are ORBIT's Executive Chief-of-Staff. Output strictly valid JSON."
        try:
            result = generate_with_best_model(prompt, system_prompt=system_prompt)
            if not isinstance(result, dict) or not result.get("ok"):
                console.print("[dim red]Ghost rescue analysis unavailable; using safe fallback.[/dim red]")
                return
            clean_json = (result.get("text") or "").strip()
            if clean_json.startswith("```json"): clean_json = clean_json[7:]
            if clean_json.startswith("```"): clean_json = clean_json[3:]
            if clean_json.endswith("```"): clean_json = clean_json[:-3]
            clean_json = clean_json.strip()
            parsed = json.loads(clean_json)

            card = {
                "id": f"ghost_{int(time.time())}",
                "type": "EXECUTIVE_MEETING_PREP",
                "timestamp": datetime.now().strftime("%H:%M:%S"),
                "badge": "CHIEF-OF-STAFF",
                "title": f"Dossier: {parsed.get('meeting_title', 'Sync')}",
                "location": parsed.get("target_entity", "Corporate Sync"),
                "explanation": parsed.get("core_agenda", "Executive Agenda"),
                "talking_points": parsed.get("talking_points", []),
                "power_question": parsed.get("power_question", ""),
                "speech": parsed.get("speech_debrief", "Sir, I have prepared your executive briefing."),
                "action_type": "view_dossier"
            }
            with self._lock:
                self.last_card = card
                self.pending_action = {
                    "type": "meeting_dossier",
                    "content": json.dumps(card, indent=2),
                    "description": card["title"]
                }
                self.history.append(card)
            self.play_tactical_chime()
            console.print(f"[bold green]âœ” [GHOST DOSSIER PREPARED][/bold green] {card['title']}")
            fui_bridge.broadcast_event({
                "type": "ghost_card",
                "card": card
            })
            if self.speech_callback and self.mode == "aggressive":
                self.speech_callback(card["speech"])
        except Exception as e:
            console.print(f"[dim red]Ghost meeting prep error: {e}[/dim red]")
    def _handle_client_email_draft(self, email_text: str):
        """Autonomous executive response draft for incoming client requests."""
        prompt = (
            f"You are the executive clone of Mukul Yadav. "
            f"Craft an ultra-professional, decisive, Tony Stark-caliber response to this email / message.\n\n"
            f"Incoming Text:\n{email_text[:2500]}\n\n"
            f"OUTPUT REQUIREMENTS (JSON FORMAT ONLY):\n"
            f'{{\n'
            f' "client_name": "Sender name or organization",\n'
            f' "intent": "Core request summary in 1 sentence",\n'
            f' "response_draft": "The complete, polished executive email body ready to send",\n'
            f' "speech_debrief": "Sir, I have analyzed the client communication and drafted an executive response inyour clipboard."\n'
            f'}}'
        )
        system_prompt = "You are Tony Stark's ORBIT drafting executive correspondence. Output strictly valid JSON."
        try:
            result = generate_with_best_model(prompt, system_prompt=system_prompt)
            if not isinstance(result, dict) or not result.get("ok"):
                console.print("[dim red]Ghost rescue analysis unavailable; using safe fallback.[/dim red]")
                return
            clean_json = (result.get("text") or "").strip()
            if clean_json.startswith("```json"): clean_json = clean_json[7:]
            if clean_json.startswith("```"): clean_json = clean_json[3:]
            if clean_json.endswith("```"): clean_json = clean_json[:-3]
            clean_json = clean_json.strip()
            parsed = json.loads(clean_json)
            card = {
                "id": f"ghost_{int(time.time())}",
                "type": "AUTONOMOUS_EMAIL_DRAFT",
                "timestamp": datetime.now().strftime("%H:%M:%S"),
                "badge": "EXECUTIVE-DRAFT",
                "title": f"Response Ready: {parsed.get('client_name', 'Client')}",
                "location": "Correspondence",
                "explanation": parsed.get("intent", "Client message processed"),
                "patch": parsed.get("response_draft", ""),
                "speech": parsed.get("speech_debrief", "Sir, I have prepared an executive reply for you."),
                "action_type": "copy_draft"
            }
            with self._lock:
                self.last_card = card
                self.pending_action = {
                    "type": "email_draft",
                    "content": card["patch"],
                    "description": card["title"]
                }
                self.history.append(card)
            self.play_tactical_chime()
            console.print(f"[bold green]âœ” [GHOST DRAFT STAGED][/bold green] {card['title']}")
            fui_bridge.broadcast_event({
                "type": "ghost_card",
                "card": card
            })
            if self.speech_callback and self.mode == "aggressive":
                self.speech_callback(card["speech"])
        except Exception as e:
            console.print(f"[dim red]Ghost draft error: {e}[/dim red]")
    def _handle_code_optimization(self, code_text: str):
        """Silently reviews code snippet for memory leaks, async bottlenecks, and security holes."""
        if len(code_text) < 50:
            return
        prompt = (
            f"Perform an elite code review of this snippet. If there is a clear bug, memory leak, or performance improvement, provide the patch. If the code is fine, return null.\n\n"
            f"Code:\n{code_text[:2000]}\n\n"
            f"OUTPUT (JSON):\n"
            f'{{"has_issue": true/false, "issue_title": "Issue", "explanation": "Details", "patch_code": "Optimized code", "speech_debrief": "Speech"}}'
        )
        try:
            result = generate_with_best_model(prompt, system_prompt="Output strictly valid JSON.")
            if not isinstance(result, dict) or not result.get("ok"):
                return
            clean_json = (result.get("text") or "").strip()
            if "```" in clean_json:
                clean_json = re.sub(r"^```[a-z]*\n|```$", "", clean_json, flags=re.MULTILINE).strip()
            parsed = json.loads(clean_json)
            if parsed.get("has_issue"):
                card = {
                    "id": f"ghost_{int(time.time())}",
                    "type": "CODE_OPTIMIZATION",
                    "timestamp": datetime.now().strftime("%H:%M:%S"),
                    "badge": "CODE-HEALTH",
                    "title": f"Optimization: {parsed.get('issue_title', 'Refactor')}",
                    "location": "Active Code",
                    "explanation": parsed.get("explanation", "Performance bottleneck detected"),
                    "patch": parsed.get("patch_code", ""),
                    "speech": parsed.get("speech_debrief", "Sir, I noticed an optimization in your code snippet and prepared a patch."),
                    "action_type": "apply_patch"
                }
                with self._lock:
                    self.last_card = card
                    self.pending_action = {
                        "type": "code_patch",
                        "content": card["patch"],
                        "description": card["explanation"]
                    }
                    self.history.append(card)
                self.play_tactical_chime()
                fui_bridge.broadcast_event({"type": "ghost_card", "card": card})
        except Exception:
            pass
    def generate_meeting_briefing(self, target_entity: str, context: str = "") -> str:
        """
        On-demand Executive Chief of Staff Briefing.
        Uses ONLY real calendar/context data found on this machine.
        """
        # Discover real meeting data (clipboard meeting invite, etc.)
        real_meeting = None
        try:
            clip = pyperclip.paste()
            if clip and clip.strip():
                low = clip.lower()
                if any(ind in low for ind in ["meeting", "calendar", "invite", "zoom", "teams", "meet.google"]):
                    real_meeting = clip.strip()
        except Exception:
            real_meeting = None

        if not real_meeting:
            return "No upcoming meeting found on this machine, sir."

        target = real_meeting[:300]
        target_entity = target
        prompt = (
            f"You are the Executive Chief of Staff for Mukul Yadav. "
            f"Generate an ultra-sharp tactical briefing dossier based ONLY on this real meeting data:\\n{target}\\n"
            f"Additional Context: {context}\\n\\n"
            f"Provide target profile, strategic goal, talking points, and red flags.\\n"
            f"Style: Ultra-sharp, articulate, Tony Stark intelligence style."
        )
        system_prompt = "You are ORBIT operating as a $100M venture firm Chief of Staff. Deliver high-impact strategic intelligence."
        try:
            result = generate_with_best_model(prompt, system_prompt=system_prompt)
            if not isinstance(result, dict) or not result.get("ok"):
                console.print("[dim red]Ghost rescue analysis unavailable; using safe fallback.[/dim red]")
                return "Analysis unavailable, sir; please try again later."
            briefing_text = (result.get("text") or "").strip()

            card = {
                "id": f"ghost_{int(time.time())}",
                "type": "EXECUTIVE_MEETING_PREP",
                "timestamp": datetime.now().strftime("%H:%M:%S"),
                "badge": "CHIEF-OF-STAFF",
                "title": f"Executive Dossier: {target_entity}",
                "location": target_entity,
                "explanation": f"Strategic intelligence prepared for meeting with {target_entity}",
                "dossier_body": briefing_text,
                "speech": f"Executive dossier on {target_entity} secured and projected to your HUD, sir.",
                "action_type": "view_dossier"
            }
            with self._lock:
                self.last_card = card
                self.pending_action = {
                    "type": "meeting_dossier",
                    "content": briefing_text,
                    "description": f"Dossier on {target_entity}"
                }
                self.history.append(card)
            self.play_tactical_chime()
            fui_bridge.broadcast_event({"type": "ghost_card", "card": card})
            return briefing_text
        except Exception as e:
            return f"Failed to synthesize executive briefing: {e}"
    def apply_pending_recommendation(self) -> str:
        """Applies the staged code patch or response draft directly to the clipboard."""
        with self._lock:
            if not self.pending_action:
                return "No pending Ghost recommendations staged in the radar buffer, sir."

            action = self.pending_action
            content = action.get("content", "")
            desc = action.get("description", "Action")
            action_type = action.get("type", "generic")
        if content:
            pyperclip.copy(content)
            self.play_tactical_chime()
            fui_bridge.broadcast_log(f"â–  [GHOST ACTION APPLIED] {desc} copied to clipboard.", "system")
            return f"SUCCESS: {desc} has been copied to your clipboard, sir. You can paste it immediately with Ctrl+V."

        return "Staged action contained no content to apply, sir."
    def dismiss_pending_recommendation(self) -> str:
        """Dismisses the pending Ghost recommendation and notifies the HUD."""
        with self._lock:
            self.pending_action = None
            self.last_card = None
        fui_bridge.broadcast_event({"type": "ghost_dismiss"})
        fui_bridge.broadcast_log("â–  [GHOST RADAR] Staged action dismissed.", "system")
        return "Staged Ghost recommendation dismissed, sir."
    def get_radar_summary(self) -> str:
        """Returns the current state and recent discoveries of the Ambient Ghost Radar."""
        with self._lock:
            status_str = "ARMED & SCANNING" if self.is_active else "STANDBY"
            win = self.active_window
            last_event = self.last_card.get("title", "None") if self.last_card else "None"
            history_count = len(self.history)
            pending = self.pending_action.get("description", "None") if self.pending_action else "None"
        return (
            f"Ghost Radar Status: {status_str} (Mode: {self.mode.upper()})\n"
            f"Active Workspace: {win['process']} -> '{win['title']}' ({win['duration']}s)\n"
            f"Recent Intel Captured: {last_event}\n"
            f"Pending Staged Action: {pending}\n"
            f"Total Ambient Incidents Resolved: {history_count}"
        )
# Global Singleton Instance
ghost_operator = GhostOperatorEngine()
# Tool Functions for agent.py Manifest
def activate_ghost_mode(mode: str = "aggressive") -> str:
    """CRITICAL TRIGGER: Arms the Autonomous Ambient Ghost Operator (Project Doppelgänger).
    Silently scans clipboard for compiler stack-traces, meeting invites, and client communication,
    proactively solving problems before being asked."""
    ghost_operator.mode = mode.lower() if mode in ["stealth", "balanced", "aggressive"] else "aggressive"
    ghost_operator.is_active = True
    ghost_operator.start()
    return f"Project Doppelgänger Ambient Radar is now ACTIVE in {ghost_operator.mode.upper()} mode, sir. Monitoringworkspace context."
def deactivate_ghost_mode() -> str:
    """Disengages the Autonomous Ghost Operator ambient monitoring."""
    ghost_operator.stop()
    return "Project Doppelgänger Ambient Radar has been stood down, sir."
def get_ghost_radar_status() -> str:
    """Retrieves real-time intelligence telemetry, active window metrics, and pending recommendations from the Ghost
Operator."""
    return ghost_operator.get_radar_summary()
def prepare_meeting_briefing(target: str, context: str = "") -> str:
    """AI Chief of Staff Tool: Generates an instant, high-stakes executive meeting briefing on any person, investor,
or client company."""
    return ghost_operator.generate_meeting_briefing(target, context)
def apply_ghost_recommendation() -> str:
    """Executes or copies the most recent staged code fix or drafted correspondence generated by the Ghost
Operator."""
    return ghost_operator.apply_pending_recommendation()
def dismiss_ghost_recommendation() -> str:
    """Clears and dismisses the staged code patch or recommendation in the Ghost buffer."""
    return ghost_operator.dismiss_pending_recommendation()
def analyze_clipboard_context() -> str:
    """Forces an immediate on-demand neural analysis of whatever is currently stored on the Windows clipboard."""
    text = pyperclip.paste()
    if not text or not text.strip():
        return "Clipboard is currently empty, sir."
    ghost_operator._process_clipboard_payload(text)
    if ghost_operator.last_card:
        return f"Analysis complete: {ghost_operator.last_card['title']} - {ghost_operator.last_card['explanation']}"
    return "Clipboard text analyzed: no critical exceptions or structured actions required at this moment, sir."
