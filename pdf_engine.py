
import os
import json
import threading
import urllib.parse
import requests
import re
import glob
import asyncio
from datetime import datetime
from io import BytesIO

from reportlab.lib.pagesizes import letter
from reportlab.lib import colors
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, PageBreak, Table, TableStyle
from reportlab.platypus import Image as RLImage
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT
from reportlab.lib.units import inch as Inches
from dotenv import load_dotenv

load_dotenv()

OUTPUT_DIR = os.path.join(os.path.expanduser("~"), "Desktop", "Orbit_Briefings")
os.makedirs(OUTPUT_DIR, exist_ok=True)

# Episode 21 & 22 Directories for Serious Mode Assets
RESEARCH_DIR = os.path.join(os.path.expanduser("~"), "Desktop", "ORBIT_Research")
SCREENSHOTS_DIR = os.path.join(RESEARCH_DIR, "Screenshots")

def clean_json_response(text: str) -> dict:
    """Regex-powered JSON sanitizer to repair corrupted AI outputs."""
    if not text or not text.strip():
        raise ValueError("Model returned an empty response.")

    text = text.strip()

    # Isolate the JSON block to strip conversational padding
    match = re.search(r'\{[\s\S]*\}', text)
    if not match:
        raise ValueError("No valid JSON structure found in model output.")

    text = match.group(0)

    # FIX 1: Double-escape raw backslashes to prevent "Invalid \escape" errors
    text = re.sub(r'\\(?![/"\\bfnrtu])', r'\\\\', text)

    # FIX 2: Strip accidental trailing commas
    text = re.sub(r',\s*([\]\}])', r'\1', text)

    try:
        return json.loads(text, strict=False)
    except Exception as e:
        print(f"[PDF_ENGINE] CRITICAL JSON PARSE ERROR: {e}")
        raise ValueError("Corrupted JSON formatting.")

def clean_unicode(text: str) -> str:
    """Strips special Unicode characters that cause black square artifacts in ReportLab."""
    if not isinstance(text, str): return text
    replacements = {
        '\u2018': "'", '\u2019': "'", '\u201A': "'", '\u201B': "'",
        '\u201C': '"', '\u201D': '"', '\u201E': '"', '\u201F': '"',
        '\u2013': '-', '\u2014': '-', '\u2010': '-', '\u2011': '-', '\u2012': '-',
        '\u2026': '...', '\xa0': ' ', '\u200B': '', '\xad': '-', '■': '-'
    }
    for bad_char, good_char in replacements.items():
        text = text.replace(bad_char, good_char)
    return ''.join(c if ord(c) < 128 else ' ' for c in text)

def sanitize_payload(data):
    """Recursively cleans all text inside the AI's generated JSON."""
    if isinstance(data, dict):
        return {k: sanitize_payload(v) for k, v in data.items()}
    elif isinstance(data, list):
        return [sanitize_payload(v) for v in data]
    elif isinstance(data, str):
        return clean_unicode(data)
    return data

def fetch_live_context(topic: str) -> str:
    print(f"[PDF_ENGINE] Initiating live web crawl for '{topic}'...")
    try:
        wiki_domain = "en.wikipedia.org"
        wiki_url = f"https://{wiki_domain}/w/api.php?action=query&prop=extracts&exintro=True&explaintext=True&titles={urllib.parse.quote(topic)}&format=json"

        headers = {"User-Agent": "ORBITResearchAgent/3.0 (ORBIT)"}

        res = requests.get(wiki_url, headers=headers, timeout=5)
        pages = res.json().get("query", {}).get("pages", {})
        for page_id, page_data in pages.items():
            if "extract" in page_data:
                print("[PDF_ENGINE] Live data successfully acquired.")
                return page_data["extract"][:2000]
    except Exception as e:
        print(f"[PDF_ENGINE] Web crawl failed: {e}")
    return "No live data retrieved. Proceed using internal expert knowledge."

def synthesize_research(topic: str, live_data: str, target_pages: str) -> dict:
    length_instruction = ""
    if str(target_pages).lower() in ["optimal", "auto", "up to you", "as of you"]:

        length_instruction = "Generate a comprehensive briefing (approx 3-5 deep dive sections) optimized for executive reading."
    else:
        try:
            pages = int(target_pages)
            sections_needed = pages * 3
            length_instruction = f"The user requested exactly {pages} pages of content. You MUST generate at least {sections_needed} distinct, highly detailed 'Deep Dive Sections' to fill this space."
        except:
            length_instruction = "Generate a highly detailed, multi-page briefing with numerous deep dive sections."

    prompt = f"""
    You are an elite corporate research analyst. Compile a comprehensive, deeply researched executive briefing on '{topic}'.
    Incorporate this live data if relevant: {live_data}

    LENGTH REQUIREMENT: {length_instruction}

    Return ONLY a valid JSON object matching this exact schema. No markdown, no conversational text. Make sure your JSON syntax
 is strictly correct.
    {{
      "title": "Professional Document Title",
      "subtitle": "Detailed Subtitle",
      "executive_summary": "A rich, 4-5 sentence high-level overview of the topic.",
      "sections": [
        {{
          "heading": "Deep Dive Section Heading",
          "content": "A highly detailed, comprehensive paragraph explaining this specific aspect."
        }}
      ],
      "comparison_table": {{
        "headers": ["Metric / Feature", "Traditional", "Next-Gen / Modern"],
        "rows": [
          ["Cost Efficiency", "Low", "High"],
          ["Processing Speed", "Sequential", "Parallel"]
        ]
      }},
      "recommendations": [
        "Actionable strategic recommendation 1",
        "Actionable strategic recommendation 2"
      ]
    }}
    Ensure you provide the requested number of deep-dive sections and a robust comparison table.
    """

    # 1. Try Groq shared provider layer (Google is voice-only)
    groq_key = os.getenv("GROQ_API_KEY")
    if groq_key:
        print("[PDF_ENGINE] Synthesizing data via Groq (shared layer)...")
        try:
            from team_agents import call_groq_pool, GROQ_MODEL_CODER
            raw = call_groq_pool(GROQ_MODEL_CODER, prompt)
            if not (isinstance(raw, str) and raw.startswith("ERROR")):
                return clean_json_response(raw)
        except Exception as e:
            print(f"[PDF_ENGINE] Groq shared layer failed: {e}")

    # 2. Try Groq (Targeted strictly to the user's dashboard provisions)
    groq_key = os.getenv("GROQ_API_KEY")
    if groq_key:
        print("[PDF_ENGINE] Synthesizing data via Groq...")
        g_host = "api.groq.com"
        groq_url = f"https://{g_host}/openai/v1/chat/completions"
        headers = {"Authorization": f"Bearer {groq_key}", "Content-Type": "application/json"}

        groq_models = ["openai/gpt-oss-120b", "openai/gpt-oss-20b", "qwen/qwen3.8-27b", "groq/compound"]

        for model_id in groq_models:
            try:
                payload = {
                    "model": model_id,
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": 0.2,
                    "response_format": {"type": "json_object"}
                }
                res = requests.post(groq_url, json=payload, headers=headers)
                if res.status_code == 200:
                    print(f"[PDF_ENGINE] Groq succeeded using model: {model_id}")
                    return clean_json_response(res.json()["choices"][0]["message"]["content"])
                else:
                    print(f"[PDF_ENGINE] Groq model '{model_id}' failed: {res.status_code}")
            except Exception:
                pass
        print("[PDF_ENGINE] All Groq models failed. Routing to OpenRouter...")

    # 3. Try OpenRouter (Massive Arsenal Auto-Hunter)
    or_key = os.getenv("OPENROUTER_API_KEY")
    if or_key:
        print("[PDF_ENGINE] Synthesizing data via OpenRouter...")
        or_host = "openrouter.ai"
        or_url = f"https://{or_host}/api/v1/chat/completions"
        headers = {
            "Authorization": f"Bearer {or_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://github.com/ORBIT",
            "X-Title": "ORBIT_Engine"
        }

        or_models = [
            "openrouter/auto",
            "openrouter/free",
            "google/gemini-1.5-flash",
            "meta-llama/llama-3.1-8b-instruct",
            "mistralai/mistral-nemo",
            "microsoft/phi-3.5-mini-128k-instruct",
            "qwen/qwen-2.5-7b-instruct",
            "google/gemini-1.5-flash:free",
            "meta-llama/llama-3.1-8b-instruct:free",
            "microsoft/phi-3-mini-128k-instruct:free",
            "mistralai/mistral-7b-instruct:free",
            "anthropic/claude-3-haiku-20240307",
            "openai/gpt-4o-mini"
        ]

        for model_id in or_models:
            try:
                payload = {
                    "model": model_id,
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": 0.2
                }
                res = requests.post(or_url, json=payload, headers=headers)
                if res.status_code == 200:
                    try:
                        json_data = clean_json_response(res.json()["choices"][0]["message"]["content"])
                        print(f"[PDF_ENGINE] OpenRouter succeeded using model: {model_id}")
                        return json_data
                    except ValueError as e:
                        print(f"[PDF_ENGINE] OpenRouter model '{model_id}' returned bad JSON: {e}")
                else:
                    print(f"[PDF_ENGINE] OpenRouter model '{model_id}' failed: {res.status_code}")
            except Exception as e:
                print(f"[PDF_ENGINE] OpenRouter Exception with {model_id}: {e}")
        print("[PDF_ENGINE] All OpenRouter models failed.")

    # 4. Strict Offline Fallback
    print("[PDF_ENGINE] All AI endpoints exhausted. Generating safe placeholder briefing.")
    return {
        "title": f"Executive Briefing: {topic}",
        "subtitle": "Automated Research Report",
        "executive_summary": "API connectivity failed across all models.",
        "sections": [{"heading": "System Error", "content": "Please verify that valid API keys are configured."}],
        "comparison_table": {"headers": ["Status", "Action Required"], "rows": [["API Error", "Check Dashboard for Limits"]]},
        "recommendations": ["Restore network connection."]
    }

def compile_pdf(topic: str, raw_data: dict) -> str:
    data = sanitize_payload(raw_data)

    safe_name = "".join(c for c in topic if c.isalnum() or c in (" ", "_")).rstrip()
    filepath = os.path.join(OUTPUT_DIR, f"{safe_name.replace(' ', '_')}_Executive_Briefing.pdf")

    doc = SimpleDocTemplate(
        filepath, pagesize=letter,
        rightMargin=50, leftMargin=50, topMargin=50, bottomMargin=50
    )

    styles = getSampleStyleSheet()

    title_style = ParagraphStyle("CoverTitle", parent=styles["Heading1"], fontSize=26, spaceAfter=20, alignment=TA_CENTER, textColor=colors.HexColor("#0f172a"))
    subtitle_style = ParagraphStyle("CoverSub", parent=styles["Normal"], fontSize=14, spaceAfter=40, alignment=TA_CENTER, textColor=colors.HexColor("#475569"))
    heading_style = ParagraphStyle("SectionHead", parent=styles["Heading2"], fontSize=16, spaceAfter=10, spaceBefore=20, textColor=colors.HexColor("#0284c7"))
    body_style = ParagraphStyle("BodyText", parent=styles["Normal"], fontSize=11, spaceAfter=12, leading=16, alignment=TA_JUSTIFY, textColor=colors.HexColor("#334155"))
    bullet_style = ParagraphStyle("BulletList", parent=styles["Normal"], fontSize=11, spaceAfter=8, leading=16, leftIndent=20,
bulletIndent=10)

    cell_style = ParagraphStyle("CellText", parent=styles["Normal"], fontSize=10, leading=14, textColor=colors.HexColor("#334155"))

    flowables = []

    # --- COVER PAGE ---
    flowables.append(Spacer(1, 2 * Inches))
    flowables.append(Paragraph(data.get("title", topic).upper(), title_style))
    flowables.append(Paragraph(data.get("subtitle", "Executive Strategic Briefing"), subtitle_style))
    flowables.append(Spacer(1, 1 * Inches))
    flowables.append(Paragraph(f"Generated by: ORBIT Autonomous Engine", ParagraphStyle("Meta", alignment=TA_CENTER, textColor
=colors.HexColor("#94a3b8"))))
    flowables.append(Paragraph(f"Date: {datetime.now().strftime('%B %d, %Y')}", ParagraphStyle("Meta", alignment=TA_CENTER, textColor=colors.HexColor("#94a3b8"))))
    flowables.append(PageBreak())

    # --- EXECUTIVE SUMMARY ---
    flowables.append(Paragraph("Executive Summary", heading_style))
    flowables.append(Paragraph(data.get("executive_summary", ""), body_style))

    # --- DEEP DIVE SECTIONS ---
    for section in data.get("sections", []):
        flowables.append(Paragraph(section.get("heading", ""), heading_style))
        flowables.append(Paragraph(section.get("content", ""), body_style))

    # --- COMPARISON TABLE ---
    table_data_raw = data.get("comparison_table", {})
    if table_data_raw and "headers" in table_data_raw and "rows" in table_data_raw:
        flowables.append(Paragraph("Strategic Matrix", heading_style))

        table_matrix = [table_data_raw["headers"]]
        for row in table_data_raw["rows"]:
            wrapped_row = [Paragraph(str(cell), cell_style) for cell in row]
            table_matrix.append(wrapped_row)

        t = Table(table_matrix, colWidths=[2.0 * Inches, 2.5 * Inches, 2.5 * Inches])

        t.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor("#0284c7")),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
            ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('BOTTOMPADDING', (0, 0), (-1, 0), 10),
            ('BACKGROUND', (0, 1), (-1, -1), colors.HexColor("#f8fafc")),
            ('GRID', (0, 0), (-1, -1), 1, colors.HexColor("#cbd5e1")),
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ]))
        flowables.append(t)
        flowables.append(Spacer(1, 0.2 * Inches))

    # --- RECOMMENDATIONS ---
    recommendations = data.get("recommendations", [])
    if recommendations:
        flowables.append(Paragraph("Actionable Recommendations", heading_style))
        for rec in recommendations:
            flowables.append(Paragraph(f" {rec}", bullet_style))

    doc.build(flowables)
    print(f"[PDF_ENGINE] PDF Typeset Complete: {filepath}")
    return filepath

def _launch_worker(filepath: str):
    try:
        os.startfile(filepath)
    except Exception as e:
        print(f"[PDF_ENGINE] Auto-launch failed: {e}")

def research_and_generate_pdf(topic: str, target_pages: str = "optimal") -> str:
    live_data = fetch_live_context(topic)
    filepath = compile_pdf(topic, synthesize_research(topic, live_data, target_pages))
    threading.Thread(target=_launch_worker, args=(filepath,), daemon=True).start()
    return f"Successfully researched and compiled a {target_pages}-page executive PDF briefing on '{topic}' and opened the document, sir."

# =========================================================================
# EPISODE 23: AUTONOMOUS SERIOUS MODE PIPELINE & VISUAL DOSSIER COMPILER
# =========================================================================

def compile_serious_dossier_pdf(topic: str, data: dict, screenshots_dir: str) -> str:
    """Takes structured JSON from Qwen2.5 and physical screenshots to compile the Master PDF Dossier."""
    data = sanitize_payload(data)
    safe_name = "".join(c for c in topic if c.isalnum() or c in (" ", "_")).rstrip().replace(" ", "_")
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filepath = os.path.join(RESEARCH_DIR, f"{safe_name}_Master_Dossier_{timestamp}.pdf")

    doc = SimpleDocTemplate(
        filepath, pagesize=letter,
        rightMargin=50, leftMargin=50, topMargin=50, bottomMargin=50
    )
    styles = getSampleStyleSheet()

    title_style = ParagraphStyle("CoverTitle", parent=styles["Heading1"], fontSize=26, spaceAfter=20, alignment=TA_CENTER, textColor=colors.HexColor("#0f172a"))
    subtitle_style = ParagraphStyle("CoverSub", parent=styles["Normal"], fontSize=14, spaceAfter=40, alignment=TA_CENTER, textColor=colors.HexColor("#475569"))
    heading_style = ParagraphStyle("SectionHead", parent=styles["Heading2"], fontSize=16, spaceAfter=10, spaceBefore=20, textColor=colors.HexColor("#0284c7"))
    body_style = ParagraphStyle("BodyText", parent=styles["Normal"], fontSize=11, spaceAfter=12, leading=16, alignment=TA_JUSTIFY, textColor=colors.HexColor("#334155"))
    bullet_style = ParagraphStyle("BulletList", parent=styles["Normal"], fontSize=11, spaceAfter=8, leading=16, leftIndent=20,
bulletIndent=10)

    flowables = []

    # --- COVER PAGE ---
    flowables.append(Spacer(1, 2 * Inches))
    flowables.append(Paragraph(f"{topic.upper()}", title_style))
    flowables.append(Paragraph("AUTONOMOUS INTELLIGENCE DOSSIER", subtitle_style))
    flowables.append(Spacer(1, 1 * Inches))
    flowables.append(Paragraph("Generated by: ORBIT Serious Mode Pipeline", ParagraphStyle("Meta", alignment=TA_CENTER, textColor=colors.HexColor("#94a3b8"))))
    flowables.append(Paragraph(f"Date: {datetime.now().strftime('%B %d, %Y')}", ParagraphStyle("Meta", alignment=TA_CENTER, textColor=colors.HexColor("#94a3b8"))))
    flowables.append(PageBreak())

    # --- LOCAL GPU INTELLIGENCE (QWEN2.5-CODER / OLLAMA) ---
    flowables.append(Paragraph("Primary Thesis", heading_style))
    flowables.append(Paragraph(data.get("primary_thesis", "No thesis extracted."), body_style))

    flowables.append(Paragraph("Key Data Points", heading_style))
    for pt in data.get("key_data_points", []):
        flowables.append(Paragraph(f" {pt}", bullet_style))

    flowables.append(Paragraph("Strategic Insights", heading_style))
    for pt in data.get("strategic_insights", []):
        flowables.append(Paragraph(f" {pt}", bullet_style))

    flowables.append(Paragraph("Future Outlook", heading_style))
    flowables.append(Paragraph(data.get("future_outlook", ""), body_style))
    flowables.append(PageBreak())

    # --- VISUAL EVIDENCE EMBEDDING (SCREENSHOTS) ---
    flowables.append(Paragraph("Captured Visual Evidence", heading_style))
    flowables.append(Paragraph("The following screenshots were autonomously captured during the live web swarm navigation:", body_style))
    flowables.append(Spacer(1, 0.2 * Inches))

    evidence_pattern = os.path.join(screenshots_dir, f"{safe_name}_evidence_*.png")
    evidence_images = glob.glob(evidence_pattern)

    if not evidence_images:
        evidence_images = sorted(glob.glob(os.path.join(screenshots_dir, "*.png")), key=os.path.getmtime, reverse=True)[:4]

    if evidence_images:
        for img_path in sorted(evidence_images):
            try:
                img = RLImage(img_path)
                img_width = 6.0 * Inches
                aspect_ratio = img.drawHeight / img.drawWidth
                img.drawWidth = img_width
                img.drawHeight = img_width * aspect_ratio

                flowables.append(img)
                flowables.append(Spacer(1, 0.3 * Inches))
            except Exception as e:
                print(f"[PDF_ENGINE] Failed to embed image {img_path}: {e}")
    else:
        flowables.append(Paragraph("No visual evidence captured during swarm execution.", body_style))

    doc.build(flowables)
    print(f"[PDF_ENGINE] Serious Mode PDF Master Dossier Complete: {filepath}")
    return filepath

def execute_serious_mode(topic: str) -> str:
    """
    THE MASTER PIPELINE (Episode 23)
    Chains Web Swarm -> Local RAG Extraction -> Visual PDF Compilation.
    """
    from web_crawler import run_autonomous_swarm
    from local_rag_engine import process_dossier_offline

    print(f"\n[SERIOUS_MODE] ■ Pipeline Activated for Target: '{topic}'")

    # 1. Autonomous Web Swarm (Harvests Text & Screenshots)
    asyncio.run(run_autonomous_swarm(topic, max_tabs=4))

    # 2. Identify the generated raw text dossier
    dossiers = glob.glob(os.path.join(RESEARCH_DIR, "*.txt"))
    if not dossiers:
        return "Critical Failure: Swarm failed to generate a local dossier."
    latest_dossier = max(dossiers, key=os.path.getctime)

    # 3. Local GPU RAG Processing (Qwen2.5 via Ollama)
    intel_dict = process_dossier_offline(latest_dossier)
    if not intel_dict:
        return "Critical Failure: Local GPU failed to extract intelligence."

    # 4. Compile the Master PDF with visual evidence embedded
    pdf_path = compile_serious_dossier_pdf(topic, intel_dict, SCREENSHOTS_DIR)

    # 5. Launch payload automatically
    threading.Thread(target=_launch_worker, args=(pdf_path,), daemon=True).start()

    return f"Serious Mode complete. Executive dossier and visual evidence on '{topic}' have been compiled and opened, sir."
