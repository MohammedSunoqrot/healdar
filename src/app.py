"""
Healdar — Health AI Regulatory Navigator
Streamlit frontend.

Theming: Streamlit draws its own widgets from the light and dark palettes in
.streamlit/config.toml and follows the visitor's system setting (switchable
from the ⋮ menu: System / Light / Dark). Healdar's own components — answer card,
references, notices — take their colours from the inherited text colour via
CSS color-mix(), so they follow whichever theme is active without the app
having to know which one that is. (The previous version repainted a "light
mode" with CSS overrides over a forced dark theme; Streamlit's widgets never
got those colours, which is why light mode had black buttons and header.)
"""

import base64
import dataclasses
import html as _html
import importlib
import json
import logging
import sys
import time as _time
from datetime import date
from pathlib import Path

import streamlit as st

SCRIPT_DIR   = Path(__file__).resolve().parent   # src/
PROJECT_ROOT = SCRIPT_DIR.parent                  # Healdar/
sys.path.insert(0, str(SCRIPT_DIR))

import config

# Hot-reload rag_pipeline on each rerun so prompt edits land without restarting
# the server. Development only: in production this rebuilds the RAGAnswer class
# on every run, which breaks isinstance checks and wastes work.
if config.DEV_MODE and "rag_pipeline" in sys.modules:
    importlib.reload(sys.modules["rag_pipeline"])

import analytics as _analytics
import attachments
import export as _export
import formatting
import stats_page
from rag_pipeline import (
    HealdarError,
    HealdarRAG,
    ModelUnavailableError,
    RAGAnswer,
    RateLimitError,
    RetrievalError,
    ServiceUnavailableError,
)

logger = logging.getLogger("healdar.app")

# ---------------------------------------------------------------------------
# Jurisdictions — keys match rag_pipeline.JURISDICTION_MAP
# ---------------------------------------------------------------------------
JURISDICTIONS = {
    "all":   {"flag": "🌍", "color": "#555B6E",
              "en": "All jurisdictions", "short_en": "All jurisdictions",
              "ar": "جميع الجهات", "short_ar": "جميع الجهات"},
    "sfda":  {"flag": "🇸🇦", "color": "#00843D",
              "en": "Saudi Arabia · SFDA, SDAIA, NHIC", "short_en": "Saudi Arabia",
              "ar": "السعودية · SFDA، SDAIA، NHIC", "short_ar": "السعودية"},
    "uae":   {"flag": "🇦🇪", "color": "#CC0001",
              "en": "UAE · Federal, DoH, DHA", "short_en": "UAE",
              "ar": "الإمارات · اتحادي، دائرة الصحة، هيئة الصحة", "short_ar": "الإمارات"},
    "qatar": {"flag": "🇶🇦", "color": "#8D1B3D",
              "en": "Qatar · MOPH, MCIT, NCSA, law", "short_en": "Qatar",
              "ar": "قطر · وزارة الصحة، الاتصالات، الأمن السيبراني، القانون", "short_ar": "قطر"},
    "eu":    {"flag": "🇪🇺", "color": "#003399",
              "en": "European Union · MDR, IVDR, AI Act", "short_en": "European Union",
              "ar": "الاتحاد الأوروبي · MDR، IVDR، AI Act", "short_ar": "الاتحاد الأوروبي"},
    "fda":   {"flag": "🇺🇸", "color": "#1A1A6E",
              "en": "United States · FDA", "short_en": "United States",
              "ar": "الولايات المتحدة · FDA", "short_ar": "الولايات المتحدة"},
    "intl":  {"flag": "🌐", "color": "#0072CE",
              "en": "International · WHO, IMDRF", "short_en": "International",
              "ar": "دولي · WHO، IMDRF", "short_ar": "دولي"},
}

# Folder tag in the index → jurisdiction key above (for colours).
JX_COLOR_MAP: dict[str, str] = {
    "EU_Legislation":    "eu",
    "EU_MDCG":           "eu",
    "EU_AI_Office":      "eu",
    "KSA_SFDA":          "sfda",
    "KSA_SDAIA":         "sfda",
    "KSA_NHIC":          "sfda",
    "Qatar_MOPH":        "qatar",
    "Qatar_MCIT":        "qatar",
    "Qatar_NCSA":        "qatar",
    "Qatar_Legislation": "qatar",
    "UAE_Federal":       "uae",
    "UAE_DoH_AbuDhabi":  "uae",
    "UAE_DHA_Dubai":     "uae",
    "USA_FDA":           "fda",
    "INT_WHO":           "intl",
    "INT_IMDRF":         "intl",
}

# ---------------------------------------------------------------------------
# UI strings (English / Arabic)
# ---------------------------------------------------------------------------
T = {
    "en": {
        "jx_label":       "Jurisdiction",
        "compare_left":   "First jurisdiction",
        "compare_right":  "Second jurisdiction",
        "about_title":    "ℹ️ About Healdar",
        "about_body":     (
            "Healdar answers questions about health-AI regulation using only official "
            "documents from Gulf, European, US and international regulators. Every claim "
            "is cited to a document and page; when the documents don't cover a question, "
            "Healdar says so instead of guessing. You can attach a PDF, Word or text "
            "file, or an image with English text, describing your product; it is used "
            "only to answer that chat and is not stored."
        ),
        "theme_hint":     "Light or dark mode follows your system. Switch any time from the ⋮ menu at the top right (System, Light or Dark).",
        "loading_index":  "Loading the regulatory index…",
        "lang_label":     "Language",
        "no_context":     "No relevant material was found in the selected documents for this question. Try another jurisdiction or rephrase.",
        "copy":           "Copy",
        "copied":         "Copied",
        "page":           "p.",
        "clear_history":  "Clear history",
        "export_pdf":     "PDF",
        "export_word":    "Word",
        "rate_limit":     "⏳ The language-model rate limit was reached — please wait a moment and try again.",
        "rate_limit_daily": "⏳ Healdar has used today's free AI allowance. It frees up again in {wait} — please try then.",
        "backup_model":   "Answered by the backup AI model, because today's allowance for the main model is used up. Quality may be a little lower than usual.",
        "uncited":        "This answer does not cite specific passages. The pages it was given are listed below — check them before relying on it.",
        "consulted":      "Pages the answer was given",
        "weak_match":     "Only loosely related material was found — verify against the source documents before relying on this.",
        "partial_answer": "The documents only partly cover this question. Treat the answer as incomplete.",
        "err_title":      "Healdar is temporarily unavailable",
        "err_model":      "The configured language model was rejected by the provider. It has most likely been retired — set GROQ_MODEL_ANSWER to a current model.",
        "err_service":    "The language-model service is unreachable right now. Please try again shortly.",
        "err_retrieval":  "The regulatory index could not be searched. This is a system fault, not an absence of regulation.",
        "err_generic":    "Something went wrong handling that request.",
        "throttled":      "You have reached this session's question limit. Please wait a little before asking again.",
        "references":     "References",
        "released":       "Released",
        "corpus_line":    "{docs} official documents · {bodies} regulators",
        "developed_by":   "Developed by",
        "followup_placeholder": "Ask a follow-up…",
        "understood_as":  "Understood as",
        "back_to_thread": "← Back to the conversation",
        "greeting":       "What would you like to know about health AI regulation?",
        "chat_placeholder": "Ask about health AI regulation…",
        "disclaimer_short": "Healdar can make mistakes. Check the cited pages. Not legal or regulatory advice.",
        "new_chat":       "New chat",
        "today":          "Today",
        "earlier":        "Earlier",
        "settings":       "Settings & about",
        "mode_single":    "One jurisdiction",
        "mode_compare":   "Compare two",
        "sources_chip":   "{n} sources",
        "step_start":     "Starting…",
        "step_translate": "Translating your question…",
        "step_plan":      "Understanding your follow-up…",
        "step_search":    "Searching {docs} official documents…",
        "step_read":      "Reading {n} passages…",
        "step_write":     "Writing the answer…",
        "step_arabic":    "Translating the answer into Arabic…",
        "step_compare":   "Searching both jurisdictions…",
        "step_done":      "Answered in {s:.0f} s",
        "step_failed":    "Something went wrong",
        "step_attach":    "Reading {name}…",
        "file_only_q":    "How do the regulations apply to the attached document?",
        "step_image":     "Reading the image (about 15 seconds)…",
        "attach_arabic_image": "Healdar cannot read Arabic text in images yet. Please attach \"{name}\" as a PDF, Word or text file instead.",
        "attach_unsupported": "Healdar can read PDF, Word (.docx) and text files, and PNG, JPG or WebP images. \"{name}\" is not one of those.",
        "attach_unreadable": "\"{name}\" could not be opened. It may be damaged or password-protected.",
        "attach_empty":   "No text could be read from \"{name}\". If it is a scan, try a PDF with selectable text.",
        "attach_truncated": "Only the first part of \"{name}\" was read, because it is very long.",
    },
    "ar": {
        "jx_label":       "الجهة التنظيمية",
        "compare_left":   "الجهة الأولى",
        "compare_right":  "الجهة الثانية",
        "about_title":    "ℹ️ حول هيلدار",
        "about_body":     (
            "يجيب هيلدار عن أسئلة تنظيم الذكاء الاصطناعي الصحي اعتماداً على الوثائق الرسمية "
            "فقط من الجهات التنظيمية الخليجية والأوروبية والأمريكية والدولية. كل معلومة موثّقة "
            "بالوثيقة ورقم الصفحة، وعندما لا تغطي الوثائق السؤال يوضّح ذلك بدلاً من التخمين. "
            "يمكنك إرفاق ملف PDF أو Word أو ملف نصي، أو صورة بنص إنجليزي، يصف منتجك، ويُستخدم للإجابة في تلك "
            "المحادثة فقط ولا يُحفظ."
        ),
        "theme_hint":     "يتبع الوضع الفاتح أو الداكن إعدادات جهازك، ويمكنك تغييره في أي وقت من قائمة ⋮ أعلى الصفحة (System / Light / Dark).",
        "loading_index":  "جارٍ تحميل فهرس الوثائق…",
        "lang_label":     "اللغة",
        "no_context":     "لم يُعثر على محتوى ذي صلة في الوثائق المختارة لهذا السؤال. جرّب جهة أخرى أو أعد صياغة السؤال.",
        "copy":           "نسخ",
        "copied":         "تم النسخ",
        "page":           "ص.",
        "clear_history":  "مسح السجل",
        "export_pdf":     "PDF",
        "export_word":    "Word",
        "rate_limit":     "⏳ تم الوصول إلى حد الطلبات — يرجى الانتظار لحظة ثم المحاولة مجدداً.",
        "rate_limit_daily": "⏳ استنفد هيلدار الحصة المجانية اليومية للذكاء الاصطناعي. ستتوفر مجدداً خلال {wait}، يُرجى المحاولة حينها.",
        "backup_model":   "أُجيب عن هذا السؤال بالنموذج الاحتياطي لأن الحصة اليومية للنموذج الرئيسي نفدت، وقد تكون الجودة أقل قليلاً من المعتاد.",
        "uncited":        "لا تستشهد هذه الإجابة بمقاطع محددة. الصفحات التي أُعطيت لها مدرجة أدناه، فتحقّق منها قبل الاعتماد عليها.",
        "consulted":      "الصفحات التي أُعطيت للإجابة",
        "weak_match":     "لم يُعثر إلا على محتوى ضعيف الصلة — يُرجى التحقق من الوثائق الرسمية قبل الاعتماد على هذه الإجابة.",
        "partial_answer": "الوثائق تغطي هذا السؤال جزئياً فقط. اعتبر الإجابة غير مكتملة.",
        "err_title":      "هيلدار غير متاح مؤقتاً",
        "err_model":      "رفض المزوّد النموذج اللغوي المُهيأ، وعلى الأرجح تم إيقافه — يُرجى ضبط GROQ_MODEL_ANSWER على نموذج حالي.",
        "err_service":    "خدمة النموذج اللغوي غير متاحة حالياً. يُرجى المحاولة بعد قليل.",
        "err_retrieval":  "تعذّر البحث في فهرس الوثائق التنظيمية. هذا خلل تقني وليس غياباً للتشريع.",
        "err_generic":    "حدث خطأ أثناء معالجة الطلب.",
        "throttled":      "لقد بلغت حد عدد الأسئلة لهذه الجلسة. يُرجى الانتظار قليلاً.",
        "references":     "المصادر",
        "released":       "تاريخ الإصدار",
        "corpus_line":    "{docs} وثيقة رسمية · {bodies} جهة تنظيمية",
        "developed_by":   "تطوير",
        "followup_placeholder": "اطرح سؤال متابعة…",
        "understood_as":  "فُهم السؤال على أنه",
        "back_to_thread": "→ العودة إلى المحادثة",
        "greeting":       "ماذا تريد أن تعرف عن تنظيم الذكاء الاصطناعي الصحي؟",
        "chat_placeholder": "اسأل عن تنظيم الذكاء الاصطناعي الصحي…",
        "disclaimer_short": "قد يخطئ هيلدار. تحقّق من الصفحات المستشهد بها. ليست استشارة قانونية أو تنظيمية.",
        "new_chat":       "محادثة جديدة",
        "today":          "اليوم",
        "earlier":        "سابقاً",
        "settings":       "الإعدادات وحول هيلدار",
        "mode_single":    "جهة واحدة",
        "mode_compare":   "مقارنة جهتين",
        "sources_chip":   "{n} مصادر",
        "step_start":     "جارٍ البدء…",
        "step_translate": "جارٍ ترجمة سؤالك…",
        "step_plan":      "جارٍ فهم سؤال المتابعة…",
        "step_search":    "جارٍ البحث في {docs} وثيقة رسمية…",
        "step_read":      "جارٍ قراءة {n} مقطعاً…",
        "step_write":     "جارٍ كتابة الإجابة…",
        "step_arabic":    "جارٍ ترجمة الإجابة إلى العربية…",
        "step_compare":   "جارٍ البحث في الجهتين…",
        "step_done":      "أُجيب خلال {s:.0f} ث",
        "step_failed":    "حدث خطأ",
        "step_attach":    "جارٍ قراءة {name}…",
        "file_only_q":    "كيف تنطبق اللوائح على المستند المرفق؟",
        "step_image":     "جارٍ قراءة الصورة (نحو 15 ثانية)…",
        "attach_arabic_image": "لا يستطيع هيلدار قراءة النص العربي في الصور بعد. يُرجى إرفاق \"{name}\" كملف PDF أو Word أو ملف نصي بدلاً من ذلك.",
        "attach_unsupported": "يستطيع هيلدار قراءة ملفات PDF وWord (.docx) والملفات النصية، وصور PNG وJPG وWebP. \"{name}\" ليس منها.",
        "attach_unreadable": "تعذّر فتح \"{name}\". قد يكون الملف تالفاً أو محمياً بكلمة مرور.",
        "attach_empty":   "تعذّرت قراءة أي نص من \"{name}\". إن كان مستنداً ممسوحاً ضوئياً، فجرّب ملف PDF بنص قابل للتحديد.",
        "attach_truncated": "قُرئ الجزء الأول فقط من \"{name}\" لأنه طويل جداً.",
    },
}

STARTERS = {
    "en": [
        "What are the post-market surveillance requirements for AI medical devices?",
        "How does SFDA regulate AI-based Software as a Medical Device?",
        "What does the EU AI Act require for high-risk medical AI systems?",
        "When is clinical decision support software regulated by the FDA?",
        "Can patient data be reused to train AI models under Saudi data protection rules?",
        "What are the IMDRF good machine learning practice principles?",
    ],
    "ar": [
        "ما هي متطلبات مراقبة ما بعد التسويق لأجهزة الذكاء الاصطناعي الطبية؟",
        "كيف تنظّم هيئة الغذاء والدواء السعودية البرمجيات الطبية القائمة على الذكاء الاصطناعي؟",
        "ما متطلبات قانون الاتحاد الأوروبي للذكاء الاصطناعي للأنظمة الطبية عالية المخاطر؟",
        "متى تخضع برمجيات دعم القرار السريري لتنظيم إدارة الغذاء والدواء الأمريكية؟",
        "ما حقوق صاحب البيانات في قانون حماية البيانات الشخصية الإماراتي؟",
        "ما مبادئ الممارسة الجيدة للتعلم الآلي الصادرة عن IMDRF؟",
    ],
}

_AR_MONTHS = ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو",
              "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"]


def release_date_label(lang: str) -> str:
    d = date.fromisoformat(config.RELEASE_DATE)
    if lang == "ar":
        return f"{d.day} {_AR_MONTHS[d.month - 1]} {d.year}"
    return d.strftime("%d %b %Y").lstrip("0")


# ---------------------------------------------------------------------------
# CSS — theme-agnostic: every colour is derived from the inherited text colour
# (currentColor) or is a brand colour that reads on both backgrounds.
# ---------------------------------------------------------------------------
_CSS = """
<style>
/* Palette (see .streamlit/config.toml). Accents are mixed with the inherited
   text colour, so one rule reads on both the light and the dark theme:
   lighter ochre on charcoal, deeper rust on cream. */
:root { --hd-accent:#B37845; --hd-sage:#5F7D76; --hd-warn:#B8692F; }
.hd-rtl { direction:rtl; text-align:right; }

/* Page: room at the bottom for the pinned message box */
.block-container { padding-top:1.6rem; padding-bottom:9rem; }
[data-testid="stBottomBlockContainer"] { max-width:52rem; margin:0 auto;
  padding-top:.6rem; padding-bottom:.5rem; }
.hd-disclaimer { text-align:center; font-size:.72rem; opacity:.55; margin-top:.2rem; }
.st-key-hd_composer { gap:.5rem !important; }
.st-key-hd_composer [data-testid="stPopover"] button { border-radius:999px; min-height:2.6rem;
  border-color:color-mix(in srgb, var(--hd-sage) 55%, transparent); white-space:nowrap; }

/* First screen */
.hd-hero { text-align:center; margin:11vh 0 1.6rem; }
.hd-hero-logo { line-height:0; }
/* Logo: see _logo_css(). Falls back to the plain name if the artwork is missing. */
.hd-logo { display:inline-block; position:relative; aspect-ratio:532/160; vertical-align:middle; }
.hd-logo-art, .hd-logo-art > span { position:absolute; inset:0; }
.hd-logo-text { display:none; font-weight:800; font-size:1.3rem; }
.hd-hero-title { font-size:1.75rem; font-weight:700; letter-spacing:-.3px; margin:.75rem 0 .4rem; }
.hd-hero-sub { font-size:.82rem; opacity:.6; }
.st-key-hd_chips_home { flex-wrap:wrap; justify-content:center; margin-top:.8rem; }
.st-key-hd_chips_home button, .st-key-hd_followups button {
  border-radius:999px; min-height:0; padding:.38rem .95rem;
  border-color:color-mix(in srgb, var(--hd-sage) 45%, transparent); }
.st-key-hd_chips_home button p, .st-key-hd_followups button p { font-size:.86rem; text-align:start; }
.st-key-hd_followups { gap:.45rem; margin:.5rem 0 .2rem; }

/* Your message */
.hd-user { display:flex; flex-direction:column; align-items:flex-end; margin:1.9rem 0 1rem; }
.hd-user-bubble { max-width:80%; padding:.65rem 1.05rem; border-radius:20px;
  background:color-mix(in srgb, var(--hd-sage) 24%, transparent);
  font-size:.98rem; line-height:1.55; white-space:pre-wrap; overflow-wrap:anywhere; }
.hd-file { font-size:.8rem; margin-bottom:.35rem; padding:.3rem .75rem; border-radius:10px;
  border:1px solid color-mix(in srgb, var(--hd-sage) 45%, transparent); max-width:80%;
  overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.hd-understood { max-width:80%; margin-top:.35rem; font-size:.76rem; opacity:.6; }

/* Healdar's answer: plain text on the page, no card */
.hd-answer { font-size:.99rem; line-height:1.75; }
.hd-answer-head { margin-bottom:.45rem; font-size:.78rem; }
.hd-jx { display:inline-flex; align-items:center; gap:.4rem; font-weight:600; opacity:.8; }
.hd-jx-dot { width:8px; height:8px; border-radius:50%; flex-shrink:0; }
.hd-note { display:flex; gap:.45rem; align-items:flex-start; margin:0 0 .7rem;
  font-size:.8rem; line-height:1.5; color:color-mix(in srgb, var(--hd-warn) 70%, currentColor); }
.no-context { opacity:.75; font-style:italic; margin:0; }
/* Windows has no flag emoji and shows "SA", "AE"... instead. A tiny bundled
   font (see _flag_css) draws them; its unicode-range limits it to the flag
   letters, so every other character keeps Streamlit's own font. Applied only
   where flags appear -- never globally, which would break the icon font. */
[data-testid="stMarkdownContainer"],
[data-baseweb="select"] div, li[role="option"], li[role="option"] * {
  font-family: "Healdar Flags", "Source Sans", "Source Sans Pro", sans-serif !important; }
/* Streamlit's container sets text-align:left, which an answer marked dir="rtl"
   inherited: Arabic ran right to left but hugged the left edge. "start"
   follows each answer's own direction. */
.hd-body, .hd-body :where(p, li, h1, h2, h3, h4, h5, h6, blockquote) { text-align:start; }
.hd-body p { margin:0 0 .75rem; }
.hd-body ul, .hd-body ol { margin:0 0 .85rem; padding-inline-start:1.4rem; }
.hd-body li { margin-bottom:.35rem; }
.hd-body .ans-h { font-weight:700; margin:1rem 0 .35rem; }
.hd-body code { font-size:.86em; padding:.05rem .3rem; border-radius:4px;
  background:color-mix(in srgb, currentColor 8%, transparent); }
.ans-table { overflow-x:auto; margin:.3rem 0 .9rem; }
.ans-table table { border-collapse:collapse; width:100%; font-size:.86rem; }
.ans-table th, .ans-table td { border:1px solid color-mix(in srgb, currentColor 15%, transparent);
  padding:.4rem .6rem; text-align:start; vertical-align:top; }
.ans-table th { background:color-mix(in srgb, var(--hd-sage) 14%, transparent); }
.fn-ref { color:color-mix(in srgb, var(--hd-accent) 78%, currentColor); font-size:.72em;
  font-weight:700; vertical-align:super; cursor:help; margin-inline-start:1px; }

/* Sources: a chip that opens the reference list */
details.hd-sources { margin-top:.35rem; }
details.hd-sources > summary { list-style:none; display:inline-flex; align-items:center; gap:.4rem;
  cursor:pointer; font-size:.8rem; padding:.24rem .8rem; border-radius:999px;
  border:1px solid color-mix(in srgb, var(--hd-sage) 50%, transparent); }
details.hd-sources > summary::-webkit-details-marker { display:none; }
details.hd-sources > summary::after { content:"▸"; font-size:.7rem; opacity:.7; }
details.hd-sources[open] > summary::after { content:"▾"; }
details.hd-sources > summary:hover { background:color-mix(in srgb, var(--hd-sage) 14%, transparent); }
.hd-sources .refs-section { margin-top:.4rem; }
.hd-sources .refs-title { display:none; }
details.ref > summary { list-style:none; display:flex; align-items:center; gap:.5rem;
  cursor:pointer; padding:.3rem .45rem; border-radius:7px; font-size:.83rem; }
details.ref > summary::-webkit-details-marker { display:none; }
details.ref > summary:hover { background:color-mix(in srgb, currentColor 6%, transparent); }
.ref-num { font-weight:700; color:color-mix(in srgb, var(--hd-accent) 78%, currentColor);
  min-width:1.7rem; font-size:.78rem; }
.ref-dot { width:8px; height:8px; border-radius:50%; flex-shrink:0; }
.ref-label { flex:1; opacity:.88; line-height:1.35; }
.ref-score { font-size:.7rem; opacity:.6; font-variant-numeric:tabular-nums; }
.ref-toggle { font-size:.7rem; opacity:.5; width:.9rem; text-align:center; }
.ref-toggle::after { content:"▾"; }
details.ref[open] .ref-toggle::after { content:"▴"; }
.ref-excerpt { margin:.15rem 0 .55rem 2.2rem; padding:.6rem .85rem; border-left:3px solid;
  border-radius:0 6px 6px 0; background:color-mix(in srgb, currentColor 4%, transparent);
  font-size:.8rem; line-height:1.6; white-space:pre-wrap; max-height:15rem; overflow:auto; }
.refs-section.hd-rtl .ref-excerpt { margin:.15rem 2.2rem .55rem 0; border-left:none;
  border-right:3px solid; border-radius:6px 0 0 6px; }

/* Actions under an answer: copy, PDF, Word, thumbs */
[class*="st-key-hd_actions"] { gap:.1rem !important; margin:.1rem 0 .3rem; }
[class*="st-key-hd_actions"] button { min-height:2rem; padding:.1rem .5rem; opacity:.72; }
[class*="st-key-hd_actions"] button:hover { opacity:1; }

/* Sidebar */
.hd-brand { margin:-.7rem 0 1rem; line-height:0; }
.sidebar-label { font-size:.68rem; font-weight:700; letter-spacing:1px; text-transform:uppercase;
  opacity:.58; margin:1rem 0 .2rem; }
.st-key-hd_history { gap:.1rem; }
.st-key-hd_history .sidebar-label { margin:1.2rem 0 1.1rem; padding-inline-start:.6rem; }
.st-key-hd_history button, .st-key-hd_history button * {
  justify-content:flex-start !important; text-align:start !important; }
.st-key-hd_history button { min-height:2.1rem; padding:.2rem .6rem; }
.st-key-hd_history button p { white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.st-key-hd_history [data-testid="stBaseButton-secondary"] { border-color:transparent;
  background:color-mix(in srgb, currentColor 10%, transparent); }
.hd-side-gap { height:1.4rem; }
.hd-foot-line { font-size:.7rem; opacity:.55; margin-top:.6rem; text-align:center; }
.hd-small { font-size:.78rem; opacity:.72; line-height:1.5; }
a.hd-li { display:inline-flex; align-items:center; gap:.35rem; margin-top:.35rem;
  padding:.25rem .65rem; border-radius:5px; background:#0A66C2; color:#fff !important;
  text-decoration:none !important; font-weight:600; font-size:.72rem; }

/* Startup error card */
.hd-card { border:1px solid color-mix(in srgb, currentColor 13%, transparent);
  border-radius:14px; padding:1.1rem 1.4rem; margin-top:2rem; }
</style>
"""


@st.cache_resource
def _flag_css() -> str:
    """The flag font as an inline @font-face (4.6 KB, subset to Healdar's five flags)."""
    path = SCRIPT_DIR / "assets" / "fonts" / "HealdarFlags.woff2"
    try:
        data = path.read_bytes()
    except OSError:
        return ""
    if not data.startswith(b"wOF2"):   # a Git LFS pointer, not the font
        return ""
    return ("<style>@font-face{font-family:'Healdar Flags';"
            f"src:url(data:font/woff2;base64,{base64.b64encode(data).decode()}) format('woff2');"
            "unicode-range:U+1F1E6-1F1FF;}</style>")


LOGO_DIR = SCRIPT_DIR / "assets" / "logo"
FAVICON = LOGO_DIR / "healdar-icon.png"


def _png_data_uri(path: Path) -> str:
    """A PNG as a data URI, or "" if it is missing or a Git LFS pointer."""
    try:
        data = path.read_bytes()
    except OSError:
        return ""
    if not data.startswith(b"\x89PNG"):
        return ""
    return "data:image/png;base64," + base64.b64encode(data).decode()


@st.cache_resource
def _logo_css() -> str:
    """
    The logo in two layers. The lettering is a mask filled with the page's
    text colour, so it is dark on the light theme and light on the dark one
    with no need to know which theme is showing (Streamlit's own reading of
    it can be wrong on first load, which would put white text on white). The
    teal arcs are drawn as they are.
    """
    word = _png_data_uri(LOGO_DIR / "healdar-wordmark-mask.png")
    arcs = _png_data_uri(LOGO_DIR / "healdar-arcs.png")
    if not (word and arcs):
        return "<style>.hd-logo-art{display:none}.hd-logo-text{display:inline}</style>"
    return (
        "<style>"
        f".hd-logo-word{{background:currentColor;-webkit-mask:url({word}) center/100% 100% no-repeat;"
        f"mask:url({word}) center/100% 100% no-repeat;}}"
        f".hd-logo-arcs{{background:url({arcs}) center/100% 100% no-repeat;}}"
        "</style>"
    )


def logo_html(height: int) -> str:
    """The Healdar logo, ``height`` pixels tall, in whichever theme is active."""
    return (f'<span class="hd-logo" role="img" aria-label="Healdar" style="height:{height}px">'
            f'<span class="hd-logo-art"><span class="hd-logo-word"></span>'
            f'<span class="hd-logo-arcs"></span></span>'
            f'<span class="hd-logo-text">Healdar</span></span>')


def inject_css() -> None:
    st.markdown(_CSS + _flag_css() + _logo_css(), unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Cached resources
# ---------------------------------------------------------------------------
_RAG_VERSION = "9"   # bump to invalidate st.cache_resource after pipeline changes


@st.cache_resource(show_spinner=False)
def load_rag(v: str = _RAG_VERSION) -> HealdarRAG:
    return HealdarRAG()


@st.cache_data(show_spinner=False)
def corpus_stats() -> tuple[int, int]:
    """(documents, regulator folders) in the committed index — shown under the title."""
    try:
        chunks = json.loads(config.CHUNKS_FILE.read_text(encoding="utf-8"))
        docs = {c["metadata"]["filename"] for c in chunks}
        bodies = {c["metadata"]["jurisdiction"] for c in chunks}
        return len(docs), len(bodies)
    except Exception:
        return 0, 0


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------
def jx_color(jurisdiction: str) -> str:
    key = JX_COLOR_MAP.get(jurisdiction, "all")
    return JURISDICTIONS.get(key, JURISDICTIONS["all"])["color"]


def jx_display(jx_key: str, lang: str) -> str:
    j = JURISDICTIONS[jx_key]
    return f'{j["flag"]} {j[lang]}'


def jx_label(value, lang: str) -> str:
    """Picker label for a code; any other value is shown as it is, never raised on."""
    return jx_display(value, lang) if value in JURISDICTIONS else str(value)


def jx_short(jx_key: str, lang: str) -> str:
    return JURISDICTIONS[jx_key][f"short_{lang}"]


def prettify_filename(filename: str) -> str:
    """"SFDA_MDS-G010_AI-ML_Guidance_2023.pdf" → "SFDA MDS-G010 AI-ML Guidance 2023"."""
    return Path(filename).stem.replace("_", " ")


def jx_tag_html(jx_key: str, lang: str) -> str:
    j = JURISDICTIONS[jx_key]
    return (f'<span class="hd-jx"><span class="hd-jx-dot" style="background:{j["color"]}"></span>'
            f'{j["flag"]} {_html.escape(jx_short(jx_key, lang))}</span>')


def _tidy_excerpt(text: str, limit: int = 1800) -> str:
    lines = [ln.rstrip() for ln in (text or "").strip().splitlines()]
    out, blank = [], 0
    for ln in lines:
        blank = blank + 1 if not ln.strip() else 0
        if blank <= 1:
            out.append(ln)
    tidy = "\n".join(out)
    return tidy[:limit].rstrip() + ("…" if len(tidy) > limit else "")


def text_to_html(text: str, ref_tooltips: dict | None = None) -> str:
    """
    Answer text → safe HTML. Markdown is rendered (never shown raw), and
    [Source N] becomes a footnote superscript with an optional hover tooltip.
    """
    def _ref_tag(m) -> str:
        n = int(m.group(1))
        tip = (ref_tooltips or {}).get(n, "")
        title = f' title="{_html.escape(tip)}"' if tip else ""
        return f'<sup class="fn-ref"{title}>[{n}]</sup>'

    return formatting.to_html(text, cite=_ref_tag)


def source_strip_html(indexed_sources: list[tuple[int, dict]], lang: str, card_id: str,
                      title: str | None = None) -> str:
    """
    Numbered reference list matching the [N] superscripts in the answer.
    Each entry is a native <details> element: click to read the passage.
    """
    if not indexed_sources:
        return ""
    page_lbl = T[lang]["page"]
    rtl = " hd-rtl" if lang == "ar" else ""
    rows = []
    for idx, s in indexed_sources:
        color = jx_color(s.get("jurisdiction", ""))
        name = _html.escape(prettify_filename(s.get("filename", "")))
        rel = s.get("relevance")
        score = (f'<span class="ref-score">{round(float(rel) * 100)}%</span>'
                 if isinstance(rel, (int, float)) else "")
        excerpt = _html.escape(_tidy_excerpt(s.get("text") or ""))
        rows.append(
            f'<details class="ref" id="rref-{card_id}-{idx}">'
            f'<summary><span class="ref-num">[{idx}]</span>'
            f'<span class="ref-dot" style="background:{color}"></span>'
            f'<span class="ref-label">{name} · {page_lbl}{s.get("page_number", "")}</span>'
            f'{score}<span class="ref-toggle"></span></summary>'
            f'<div class="ref-excerpt" dir="auto" style="border-color:{color}">{excerpt}</div>'
            f'</details>'
        )
    return (f'<div class="refs-section{rtl}"><div class="refs-title">'
            f'{_html.escape(title or T[lang]["references"])}</div>{"".join(rows)}</div>')


def displayed_sources(result: RAGAnswer) -> tuple[list[tuple[int, dict]], bool]:
    """
    The reference list to show under an answer, and whether the answer cited
    nothing. An uncited answer still lists every page it was given -- the
    backup models do not always follow the citation rule, and hiding the
    evidence would be worse than admitting that.
    """
    cited = select_cited_sources(result.answer, result.sources)
    uncited = not result.no_context and not cited and bool(result.sources)
    return (list(enumerate(result.sources, start=1)) if uncited else cited), uncited


def select_cited_sources(answer: str, sources: list[dict]) -> list[tuple[int, dict]]:
    """
    Pair each [Source N] cited in `answer` with sources[N-1].

    `sources` IS the citation numbering: the pipeline merges same-page passages
    before building the prompt, so entry N is exactly what the model saw as
    [Source N]. Never re-order or re-number it here — the previous version
    deduplicated and re-indexed at render time, which shifted every reference
    and silently dropped any citation past the end of the shortened list.
    """
    cited = {int(n) for n in config.CITATION_RE.findall(answer)}
    indexed = [(i, s) for i, s in enumerate(sources, start=1) if i in cited]
    # A citation pointing past the end means something upstream went out of
    # sync. Show every source rather than a misleadingly partial list.
    if cited and not indexed:
        return list(enumerate(sources, start=1))
    return indexed


def history_items(chat_history: list) -> list[dict]:
    """
    The sidebar list: one row per conversation, titled by its first question,
    and one per comparison -- most recently active first, so a conversation
    picked up again moves back to the top.
    """
    items: list[dict] = []
    by_conv: dict[int, dict] = {}
    for idx, e in enumerate(chat_history):
        if e.get("mode") == "single":
            conv = e.get("conv", 0)
            item = by_conv.get(conv)
            if item is None:
                item = by_conv[conv] = {"kind": "conv", "key": conv,
                                        "title": e["question"], "turns": 0}
                items.append(item)
            item["turns"] += 1
            item["last"] = idx
        else:
            items.append({"kind": "compare", "key": idx, "title": e["question"],
                          "turns": 1, "last": idx})
    return sorted(items, key=lambda it: it["last"], reverse=True)


def build_history_context(chat_history: list) -> list[dict] | None:
    """Last 3 single-mode turns (English text, with each answer's sources) for follow-ups."""
    single = [
        {"question_en": e["result"].question_en, "answer_en": e["result"].answer_en,
         "sources": e["result"].sources}
        for e in chat_history
        if e.get("mode") == "single"
        and e["result"].question_en
        and e["result"].answer_en
    ]
    return single[-3:] if single else None


def _copy_component_html(text: str, label_copy: str, label_copied: str) -> str:
    # json.dumps alone is not enough inside a <script> block: a literal
    # "</script>" in the answer text would close the tag early.
    text_js = json.dumps(text).replace("</", "<\\/")
    copy_js = json.dumps(label_copy)
    done_js = json.dumps(label_copied)
    # Runs in an iframe that cannot see the app theme, so it uses a neutral
    # grey that reads on both light and dark backgrounds.
    return (
        '<!DOCTYPE html><html><head><meta charset="utf-8"><style>'
        '*{margin:0;padding:0;box-sizing:border-box}'
        'body{background:transparent;font-family:"Source Sans Pro","Source Sans",sans-serif}'
        'button{display:inline-flex;align-items:center;gap:6px;background:transparent;border:none;'
        'color:#8a929f;border-radius:8px;font-size:14px;cursor:pointer;height:32px;padding:0 8px}'
        'button:hover{background:rgba(128,138,150,.16);color:#C08A55}'
        'svg{width:15px;height:15px}'
        '</style></head><body><button id="cb">'
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" '
        'stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="9" width="13" height="13" rx="2"/>'
        '<path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>'
        '<span id="lb"></span></button><script>'
        f'var TEXT={text_js},COPY={copy_js},DONE={done_js};'
        'var b=document.getElementById("cb"),l=document.getElementById("lb");l.textContent=COPY;'
        'b.addEventListener("click",function(){'
        'function done(){l.textContent=DONE;setTimeout(function(){l.textContent=COPY;},1500);}'
        'if(navigator.clipboard){navigator.clipboard.writeText(TEXT).then(done,fallback);}else{fallback();}'
        'function fallback(){var t=document.createElement("textarea");t.value=TEXT;'
        't.style.cssText="position:fixed;opacity:0";document.body.appendChild(t);t.select();'
        'try{document.execCommand("copy")}catch(e){}document.body.removeChild(t);done();}'
        '});</script></body></html>'
    )


@st.cache_data(show_spinner=False, max_entries=64)
def _pdf_bytes(question, answer, sources, jx_label, question_original,
               question_en="", answer_en="") -> bytes:
    return _export.to_pdf(question=question, answer=answer, sources=sources,
                          jurisdiction=jx_label, question_original=question_original,
                          question_en=question_en, answer_en=answer_en)


@st.cache_data(show_spinner=False, max_entries=64)
def _docx_bytes(question, answer, sources, jx_label, lang) -> bytes:
    return _export.to_docx(question=question, answer=answer, sources=sources,
                           jurisdiction=jx_label, lang=lang)


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------
def understood_as(result: RAGAnswer) -> str:
    """The rewritten question behind a follow-up, when it differs from what was typed."""
    searched = (getattr(result, "search_question", "") or "").strip()
    asked = (result.question_en or result.question or "").strip()
    return searched if searched and searched.lower() != asked.lower() else ""


def render_question_bubble(question: str, lang: str, understood: str = "",
                           attachment: str = "") -> None:
    """Your message, on the right (on the left in the Arabic interface)."""
    side = ' dir="rtl"' if lang == "ar" else ""
    file_chip = (f'<div class="hd-file">📎 <span dir="auto">{_html.escape(attachment)}</span></div>'
                 if attachment else "")
    text_dir = "rtl" if formatting.is_rtl_text(question) else "ltr"
    # A rewritten follow-up is shown, so the reader can see what was searched.
    extra = (f'<div class="hd-understood">{_html.escape(T[lang]["understood_as"])}: '
             f'<span dir="ltr">{_html.escape(understood)}</span></div>' if understood else "")
    st.markdown(f'<div class="hd-user"{side}>{file_chip}<div class="hd-user-bubble" dir="{text_dir}">'
                f'{_html.escape(question)}</div>{extra}</div>', unsafe_allow_html=True)


def _on_feedback(entry: dict, key: str) -> None:
    """Keep the visitor's 👍/👎 with the answer, and in the usage records."""
    score = st.session_state.get(key)
    entry["feedback"] = score
    _analytics.log_feedback(entry.get("qid"), score)


def render_answer(result: RAGAnswer, jx_key: str, lang: str, card_id: str = "",
                  entry: dict | None = None) -> None:
    card_id = card_id or jx_key
    indexed_cited = select_cited_sources(result.answer, result.sources)
    strip_sources, uncited = displayed_sources(result)
    tooltips = {
        idx: f"{prettify_filename(s['filename'])} · {T[lang]['page']}{s['page_number']}"
        for idx, s in indexed_cited
    }

    # Say plainly when the evidence is thin -- in one quiet line rather than a
    # stack of banners, but never left out.
    notices = []
    if not result.no_context:
        used = getattr(result, "model", "")
        if used and used != config.GROQ_MODEL_ANSWER:
            notices.append(T[lang]["backup_model"])
        if uncited:
            notices.append(T[lang]["uncited"])
        if getattr(result, "quality", "ok") == "weak":
            notices.append(T[lang]["weak_match"])
        if getattr(result, "coverage", "full") == "partial":
            notices.append(T[lang]["partial_answer"])
    note_html = (f'<div class="hd-note"><span>⚠</span><span>'
                 f'{" ".join(_html.escape(n) for n in notices)}</span></div>' if notices else "")

    # Direction follows the answer, not the interface: an Arabic question asked
    # with the English interface got its Arabic answer laid out left to right.
    rtl_answer = formatting.is_rtl_text(result.answer)
    dir_attr = ' dir="rtl"' if rtl_answer else ""
    head = f'<div class="hd-answer-head">{jx_tag_html(jx_key, lang)}</div>'
    if result.no_context:
        body = f'<p class="no-context">{_html.escape(T[lang]["no_context"])}</p>'
        sources_html = ""
    else:
        body = f'{note_html}<div class="hd-body">{text_to_html(result.answer, tooltips)}</div>'
        label = T[lang]["consulted"] if uncited else T[lang]["sources_chip"].format(n=len(strip_sources))
        sources_html = (f'<details class="hd-sources"><summary>{_html.escape(label)}</summary>'
                        f'{source_strip_html(strip_sources, lang, card_id)}</details>'
                        if strip_sources else "")
    st.markdown(f'<div class="hd-answer"{dir_attr}>{head}{body}{sources_html}</div>',
                unsafe_allow_html=True)

    if result.no_context:
        return

    plain = formatting.to_plain(config.CITATION_RE.sub(r"[\1]", result.answer))
    fname = f"healdar_{jx_key}_{_export._file_date()}"
    label = jx_short(jx_key, "en")
    sources = tuple(strip_sources)
    with st.container(horizontal=True, gap="small", vertical_alignment="center",
                      key=f"hd_actions_{card_id}"):
        st.iframe(_copy_component_html(plain, T[lang]["copy"], T[lang]["copied"]),
                  height=34, width=92)
        st.download_button(
            T[lang]["export_pdf"],
            # An Arabic answer exports in Arabic; its English version is the
            # fallback if the bundled Arabic font cannot be loaded.
            (_pdf_bytes(result.question, result.answer, sources, label, "",
                        result.question_en, result.answer_en) if rtl_answer else
             _pdf_bytes(result.question_en or result.question,
                        result.answer_en or result.answer, sources, label, result.question)),
            file_name=f"{fname}.pdf", mime="application/pdf", type="tertiary",
            icon=":material/picture_as_pdf:", key=f"pdf_{card_id}_{id(result)}",
        )
        st.download_button(
            T[lang]["export_word"],
            _docx_bytes(result.question, result.answer, sources, label,
                        "ar" if rtl_answer else "en"),
            file_name=f"{fname}.docx",
            mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            type="tertiary", icon=":material/description:", key=f"word_{card_id}_{id(result)}",
        )
        if entry is not None and entry.get("qid"):
            fb_key = f"fb_{entry['qid']}"
            st.feedback("thumbs", key=fb_key, default=entry.get("feedback"),
                        on_change=_on_feedback, args=(entry, fb_key))


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------
def wait_text(seconds: float | None, lang: str) -> str:
    """Groq's retry-after in words: "about 31 minutes", "about 2 hours 5 minutes"."""
    if not seconds:
        return "a little while" if lang == "en" else "وقت قصير"
    hours, minutes = divmod(max(1, round(seconds / 60)), 60)
    if lang == "ar":
        parts = ([f"{hours} ساعة"] if hours else []) + ([f"{minutes} دقيقة"] if minutes else [])
        return "نحو " + " و".join(parts)
    parts = ([f"{hours} hour{'s' if hours != 1 else ''}"] if hours else []) + \
            ([f"{minutes} minute{'s' if minutes != 1 else ''}"] if minutes else [])
    return "about " + " ".join(parts)


def error_message(exc: Exception, lang: str) -> str:
    if isinstance(exc, RateLimitError):
        # A used-up daily allowance is not "wait a moment": say when it frees up.
        if getattr(exc, "daily", False):
            return T[lang]["rate_limit_daily"].format(
                wait=wait_text(getattr(exc, "retry_after", None), lang))
        return T[lang]["rate_limit"]
    if isinstance(exc, ModelUnavailableError):
        return T[lang]["err_model"]
    if isinstance(exc, ServiceUnavailableError):
        return T[lang]["err_service"]
    if isinstance(exc, RetrievalError):
        return T[lang]["err_retrieval"]
    return T[lang]["err_generic"]


def show_error(exc: Exception, lang: str) -> None:
    """Warn the user, and log the real cause for whoever runs the service."""
    logger.warning("Query failed: %s: %s", type(exc).__name__, exc)
    st.warning(error_message(exc, lang))


def render_unavailable(exc: Exception, lang: str) -> None:
    """Failure card for when the pipeline cannot start at all."""
    logger.error("Startup failed: %s: %s", type(exc).__name__, exc, exc_info=True)
    rtl = " hd-rtl" if lang == "ar" else ""
    st.markdown(
        f'<div class="hd-card{rtl}"><h4 style="margin-top:0">⚠️ {_html.escape(T[lang]["err_title"])}</h4>'
        f'<p>{_html.escape(error_message(exc, lang))}</p>'
        f'<p class="hd-small">{_html.escape(f"{type(exc).__name__}: {exc}")}</p></div>',
        unsafe_allow_html=True,
    )


# ---------------------------------------------------------------------------
# Per-session throttle
# ---------------------------------------------------------------------------
def throttle_exceeded() -> bool:
    """
    Has this session used up its query allowance?

    Pure check with no side effect. Streamlit re-runs the whole script on every
    interaction — a language switch, a history click — so a check that also
    *recorded* a query would drain the allowance without any model call ever
    being made. Recording is record_query()'s job, and it is called only where
    a request is actually about to be issued.

    Disabled unless HEALDAR_RATE_LIMIT_QUERIES is set.
    """
    if config.RATE_LIMIT_QUERIES <= 0:
        return False
    now = _time.time()
    recent = [t for t in st.session_state.get("query_times", [])
              if now - t < config.RATE_LIMIT_WINDOW]
    st.session_state.query_times = recent
    return len(recent) >= config.RATE_LIMIT_QUERIES


def record_query() -> None:
    """Count one query against the session allowance."""
    if config.RATE_LIMIT_QUERIES <= 0:
        return
    st.session_state.query_times = [*st.session_state.get("query_times", []), _time.time()]


# ---------------------------------------------------------------------------
# Optional disk persistence of chat history (off by default)
# ---------------------------------------------------------------------------
_SESSION_FILE = PROJECT_ROOT / "data" / "runtime" / "last_session.json"
_MAX_PERSISTED = 15


def _serialise_entry(entry: dict) -> dict:
    e = dict(entry)
    for key in ("result", "result_l", "result_r"):
        val = e.get(key)
        if val is not None and dataclasses.is_dataclass(val) and not isinstance(val, type):
            e[key] = dataclasses.asdict(val)
    return e


def _deserialise_entry(entry: dict) -> dict:
    e = dict(entry)
    for key in ("result", "result_l", "result_r"):
        if key in e and isinstance(e[key], dict):
            e[key] = RAGAnswer(**e[key])
    return e


def save_session(chat_history: list) -> None:
    """
    Write recent history to disk. Off by default: the file is process-wide, not
    per-visitor, so on a shared deployment it would show one person's questions
    and answers to the next person who loads the page.
    """
    if not config.PERSIST_SESSION:
        return
    try:
        payload = [_serialise_entry(e) for e in chat_history[-_MAX_PERSISTED:]]
        _SESSION_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                                 encoding="utf-8")
    except Exception:
        pass


def load_session() -> list:
    if not config.PERSIST_SESSION:
        return []
    try:
        if not _SESSION_FILE.exists():
            return []
        return [_deserialise_entry(e)
                for e in json.loads(_SESSION_FILE.read_text(encoding="utf-8"))]
    except Exception:
        return []


# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------
def init_state() -> None:
    if "chat_history" not in st.session_state:
        persisted = load_session()
        if persisted:
            st.session_state["chat_history"] = persisted
            st.session_state["conv_seq"] = max((e.get("conv", 0) for e in persisted), default=0)
            last = persisted[-1]
            if last.get("mode") == "single":
                st.session_state["last_result"] = last["result"]
                st.session_state["active_conv"] = last.get("conv", 0)
                st.session_state["used_jx"] = last.get("jurisdiction")
            elif last.get("mode") == "compare":
                st.session_state["last_result_l"] = last["result_l"]
                st.session_state["last_result_r"] = last["result_r"]
                st.session_state["used_jx_l"] = last.get("jx_l")
                st.session_state["used_jx_r"] = last.get("jx_r")

    defaults: dict = {
        "lang": "en", "compare": False, "pending_q": None, "cmp_from": 0,
        "pending_attach": None, "conv_attach": {}, "cmp_attach": None, "attach_notice": None,
        "scroll_latest": False, "active_conv": 1, "conv_seq": 1,
        "last_jx": "all", "last_result": None,
        "last_jx_l": "sfda", "last_jx_r": "eu",
        "last_result_l": None, "last_result_r": None,
        "used_jx": None, "used_jx_l": None, "used_jx_r": None,
        "chat_history": [], "selected_hist_idx": None,
    }
    for k, v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v


def _ask_starter(question: str) -> None:
    """Suggestion chips ask directly."""
    st.session_state.pending_q = question
    st.session_state.selected_hist_idx = None


def _on_chat_submit() -> None:
    """Queue the typed question, and read any attached document, for the page to run."""
    ss = st.session_state
    value = ss.get("chat_box")
    if not value:
        return
    q = (value.text or "").strip()
    files = list(value.files or [])
    attachment = None
    if files:
        upload = files[0]
        if attachments.is_image(upload.name) and config.VISION_ENABLED:
            ss.pending_q = q or T[ss.lang]["file_only_q"]
            ss.pending_attach = attachments.PendingFile(upload.name, upload.getvalue())
            ss.selected_hist_idx = None
            return
        try:
            attachment = attachments.read(upload.name, upload.getvalue())
        except attachments.AttachmentError as err:
            ss.attach_notice = ("error", f"attach_{err.code}", err.name)
            return   # nothing is asked: the visitor can attach another file
        if attachment.truncated:
            ss.attach_notice = ("info", "attach_truncated", attachment.name)
    if not (q or attachment):
        return
    ss.pending_q = q or T[ss.lang]["file_only_q"]
    ss.pending_attach = attachment
    ss.selected_hist_idx = None


def _new_conversation() -> None:
    """Start a fresh chat. Earlier ones stay in the sidebar, ready to reopen."""
    st.session_state.conv_seq += 1
    st.session_state.active_conv = st.session_state.conv_seq
    st.session_state.selected_hist_idx = None
    # A comparison made before this point belongs to the previous chat.
    st.session_state.cmp_from = len(st.session_state.chat_history)
    st.session_state.cmp_attach = None


def _back_to_thread() -> None:
    st.session_state.selected_hist_idx = None


def current_thread() -> list[dict]:
    """The open conversation's turns, oldest first."""
    conv = st.session_state.get("active_conv", 1)
    return [e for e in st.session_state.chat_history
            if e.get("mode") == "single" and e.get("conv", 0) == conv]


def _open_conversation(conv: int) -> None:
    """Reopen an earlier conversation where it left off, ready for a follow-up."""
    ss = st.session_state
    ss.active_conv = conv
    ss.selected_hist_idx = None
    ss.compare = False
    turns = current_thread()
    if turns:   # carry on in the jurisdiction that conversation used
        ss.last_jx = turns[-1].get("jurisdiction", ss.last_jx)
    _forget_picker()
    ss.scroll_latest = True


def _open_comparison(idx: int) -> None:
    st.session_state.selected_hist_idx = idx


def _clear_history() -> None:
    for key in ("last_result", "last_result_l", "last_result_r",
                "used_jx", "used_jx_l", "used_jx_r", "selected_hist_idx"):
        st.session_state[key] = None
    st.session_state.chat_history = []
    st.session_state.conv_attach = {}
    _new_conversation()
    save_session([])


_PICKER_WIDGETS = ("w_mode", "w_jx", "w_jx_l", "w_jx_r")


def picker_key(widget: str, lang: str) -> str:
    """
    One set of picker widgets per language. Switching language changes how
    the options are labelled, and the browser then sent back the old English
    label ("🇸🇦 Saudi Arabia · SFDA, SDAIA, NHIC") instead of the code
    ("sfda"), which broke every question in Arabic mode. A fresh widget per
    language is seeded from the saved choice instead.
    """
    return f"{widget}_{lang}"


def _forget_picker() -> None:
    """Drop the picker widgets, so they are drawn again from the saved choice."""
    for widget in _PICKER_WIDGETS:
        for lang in ("en", "ar"):
            st.session_state.pop(picker_key(widget, lang), None)


def jx_from_widget(value, allowed: list[str], fallback: str) -> str:
    """
    A jurisdiction code from a picker value. Accepts the code, or its label in
    either language; anything else keeps the last good choice.
    """
    if value in allowed:
        return value
    for key in allowed:
        if value in {jx_display(key, "en"), jx_display(key, "ar"),
                     jx_short(key, "en"), jx_short(key, "ar")}:
            return key
    return fallback


def mode_from_widget(value, fallback: bool) -> bool:
    """True for comparison mode, from the mode picker's code or label."""
    if value in ("compare", T["en"]["mode_compare"], T["ar"]["mode_compare"]):
        return True
    if value in ("single", T["en"]["mode_single"], T["ar"]["mode_single"]):
        return False
    return fallback


def _sync_picker(lang: str) -> None:
    """
    Copy the jurisdiction picker into the app's own state. As a callback it
    runs before the page is drawn, so the view always matches the choice.
    """
    ss = st.session_state
    keys = list(JURISDICTIONS)
    cmp_keys = [k for k in keys if k != "all"]
    ss.compare = mode_from_widget(ss.get(picker_key("w_mode", lang)), ss.compare)
    ss.last_jx = jx_from_widget(ss.get(picker_key("w_jx", lang)), keys, ss.last_jx)
    ss.last_jx_l = jx_from_widget(ss.get(picker_key("w_jx_l", lang)), cmp_keys, ss.last_jx_l)
    ss.last_jx_r = jx_from_widget(ss.get(picker_key("w_jx_r", lang)), cmp_keys, ss.last_jx_r)
    ss.selected_hist_idx = None


def _set_language() -> None:
    st.session_state.lang = "ar" if st.session_state.w_lang == "العربية" else "en"
    _forget_picker()


# ---------------------------------------------------------------------------
# Sidebar: new chat, past chats, settings
# ---------------------------------------------------------------------------
def _history_groups(items: list[dict]) -> dict[str, list[dict]]:
    """Split the sidebar list into Today and Earlier."""
    today = date.today()
    groups: dict[str, list[dict]] = {"today": [], "earlier": []}
    for it in items:
        ts = st.session_state.chat_history[it["last"]].get("ts")
        when = date.fromtimestamp(ts) if ts else today
        groups["today" if when == today else "earlier"].append(it)
    return groups


def render_sidebar(lang: str) -> None:
    ss = st.session_state
    with st.sidebar:
        st.markdown(f'<div class="hd-brand">{logo_html(30)}</div>', unsafe_allow_html=True)
        st.button(T[lang]["new_chat"], key="new_chat", icon=":material/edit_square:",
                  width="stretch", on_click=_new_conversation)

        items = history_items(ss.chat_history)
        if items:
            sel_idx = ss.selected_hist_idx
            with st.container(key="hd_history"):
                for group, its in _history_groups(items).items():
                    if not its:
                        continue
                    st.markdown(f'<div class="sidebar-label">{T[lang][group]}</div>',
                                unsafe_allow_html=True)
                    for it in its:
                        if it["kind"] == "conv":
                            on = sel_idx is None and not ss.compare and it["key"] == ss.active_conv
                            st.button(it["title"], key=f"conv_btn_{it['key']}", width="stretch",
                                      type="secondary" if on else "tertiary", help=it["title"],
                                      on_click=_open_conversation, args=(it["key"],))
                        else:
                            on = sel_idx == it["key"]
                            st.button(it["title"], key=f"cmp_btn_{it['key']}", width="stretch",
                                      type="secondary" if on else "tertiary", help=it["title"],
                                      icon=":material/compare_arrows:",
                                      on_click=_open_comparison, args=(it["key"],))
            st.button(T[lang]["clear_history"], key="clear_hist", type="tertiary",
                      icon=":material/delete:", on_click=_clear_history)

        st.markdown('<div class="hd-side-gap"></div>', unsafe_allow_html=True)
        if "w_lang" not in ss:
            ss.w_lang = "English" if lang == "en" else "العربية"
        rtl = " hd-rtl" if lang == "ar" else ""
        with st.popover(T[lang]["settings"], icon=":material/settings:", width="stretch"):
            st.radio(T[lang]["lang_label"], ["English", "العربية"], key="w_lang",
                     horizontal=True, on_change=_set_language)
            st.divider()
            docs, bodies = corpus_stats()
            st.markdown(
                f'<div class="{rtl}"><b>{_html.escape(T[lang]["about_title"])}</b></div>'
                f'<div class="hd-small{rtl}">{_html.escape(T[lang]["about_body"])}</div>'
                + (f'<div class="hd-small{rtl}" style="margin-top:.5rem">'
                   f'{_html.escape(T[lang]["corpus_line"].format(docs=docs, bodies=bodies))}</div>'
                   if docs else "")
                + f'<div class="hd-small{rtl}" style="margin-top:.5rem">'
                  f'{_html.escape(T[lang]["theme_hint"])}</div>',
                unsafe_allow_html=True,
            )
            st.divider()
            st.markdown(
                f'<div class="hd-small">{T[lang]["developed_by"]}</div>'
                f'<div style="font-weight:700">Mohammed R. S. Sunoqrot</div>'
                f'<a class="hd-li" href="https://www.linkedin.com/in/mohammed-r-s-sunoqrot" '
                f'target="_blank" rel="noopener noreferrer">in&nbsp; LinkedIn</a>'
                f'<div class="hd-small" style="margin-top:.6rem">Healdar v{config.APP_VERSION} · '
                f'{T[lang]["released"]} {release_date_label(lang)}</div>',
                unsafe_allow_html=True,
            )
        st.markdown(f'<div class="hd-foot-line">Healdar v{config.APP_VERSION} · '
                    f'Mohammed R. S. Sunoqrot</div>', unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# The message box, with the jurisdiction picker beside it
# ---------------------------------------------------------------------------
# A fixed script (no visitor input), so letting st.html run it is safe.
_SCROLL_JS = (
    "<script>setTimeout(function(){var d=document;"
    "var q=d.querySelectorAll('.hd-user');if(q.length){q[q.length-1]"
    ".scrollIntoView({behavior:'smooth',block:'start'});}},350);</script>"
)


def picker_label(lang: str) -> str:
    ss = st.session_state
    if ss.compare:
        left, right = JURISDICTIONS[ss.last_jx_l]["flag"], JURISDICTIONS[ss.last_jx_r]["flag"]
        return (f"{left} {jx_short(ss.last_jx_l, lang)}  ⇄  "
                f"{right} {jx_short(ss.last_jx_r, lang)}")
    return f'{JURISDICTIONS[ss.last_jx]["flag"]} {jx_short(ss.last_jx, lang)}'


def _repair_choices() -> None:
    """The saved choices are always valid codes, whatever happened before."""
    ss = st.session_state
    keys = list(JURISDICTIONS)
    cmp_keys = [k for k in keys if k != "all"]
    ss.last_jx = jx_from_widget(ss.last_jx, keys, "all")
    ss.last_jx_l = jx_from_widget(ss.last_jx_l, cmp_keys, "sfda")
    ss.last_jx_r = jx_from_widget(ss.last_jx_r, cmp_keys, "eu")


def render_jx_picker(lang: str) -> None:
    ss = st.session_state
    keys = list(JURISDICTIONS)
    cmp_keys = [k for k in keys if k != "all"]
    _repair_choices()
    # Each widget is (re)seeded from the saved choice: its state is dropped
    # while it is hidden, and a value that is not a valid code is replaced.
    seeds = {"w_mode": ("compare" if ss.compare else "single", ["single", "compare"]),
             "w_jx": (ss.last_jx, keys), "w_jx_l": (ss.last_jx_l, cmp_keys),
             "w_jx_r": (ss.last_jx_r, cmp_keys)}
    for widget, (value, allowed) in seeds.items():
        key = picker_key(widget, lang)
        if ss.get(key) not in allowed:
            ss[key] = value
    with st.popover(picker_label(lang), help=T[lang]["jx_label"]):
        st.segmented_control(
            T[lang]["jx_label"], ["single", "compare"], key=picker_key("w_mode", lang),
            required=True, label_visibility="collapsed",
            format_func=lambda m: T[lang]["mode_single" if m == "single" else "mode_compare"],
            on_change=_sync_picker, args=(lang,),
        )
        if ss[picker_key("w_mode", lang)] == "compare":
            for side, label in (("l", "compare_left"), ("r", "compare_right")):
                st.selectbox(T[lang][label], cmp_keys, key=picker_key(f"w_jx_{side}", lang),
                             format_func=lambda k: jx_label(k, lang),
                             on_change=_sync_picker, args=(lang,))
        else:
            st.radio(T[lang]["jx_label"], keys, key=picker_key("w_jx", lang),
                     label_visibility="collapsed", format_func=lambda k: jx_label(k, lang),
                     on_change=_sync_picker, args=(lang,))


def render_composer(lang: str, placeholder: str, pinned: bool = True) -> None:
    """Message box: pinned to the bottom in a chat, centred on the first screen."""
    with st.bottom if pinned else st.container():
        with st.container(horizontal=True, vertical_alignment="center", key="hd_composer"):
            render_jx_picker(lang)
            st.chat_input(placeholder, key="chat_box", on_submit=_on_chat_submit,
                          accept_file=True, file_type=list(attachments.FILE_TYPES),
                          max_upload_size=attachments.MAX_UPLOAD_MB)
        st.markdown(f'<div class="hd-disclaimer">{_html.escape(T[lang]["disclaimer_short"])}</div>',
                    unsafe_allow_html=True)


def render_home(lang: str) -> None:
    """First screen: a greeting, the message box in the middle, four suggestions."""
    docs, bodies = corpus_stats()
    rtl = " hd-rtl" if lang == "ar" else ""
    sub = (_html.escape(T[lang]["corpus_line"].format(docs=docs, bodies=bodies)) + " · "
           if docs else "") + f"v{config.APP_VERSION}"
    _, mid, _ = st.columns([1, 5, 1])
    with mid:
        st.markdown(
            f'<div class="hd-hero"><div class="hd-hero-logo">{logo_html(64)}</div>'
            f'<div class="hd-hero-title{rtl}" style="text-align:center">'
            f'{_html.escape(T[lang]["greeting"])}</div>'
            f'<div class="hd-hero-sub">{sub}</div></div>',
            unsafe_allow_html=True,
        )
        render_composer(lang, T[lang]["chat_placeholder"], pinned=False)
        with st.container(horizontal=True, gap="small", key="hd_chips_home"):
            for i, s in enumerate(STARTERS[lang][:4]):
                st.button(s, key=f"starter_{lang}_{i}", on_click=_ask_starter, args=(s,))


def _take_pending(lang: str) -> str | None:
    """The queued question, if any -- unless this session is over its limit."""
    notice = st.session_state.attach_notice
    if notice:
        st.session_state.attach_notice = None
        kind, key, name = notice
        (st.warning if kind == "error" else st.info)(T[lang][key].format(name=name))
    q = st.session_state.pending_q
    st.session_state.pending_q = None
    if q and throttle_exceeded():
        st.warning(T[lang]["throttled"])
        st.session_state.pending_attach = None
        return None
    return q


def _take_attachment() -> attachments.Attachment | None:
    """The document sent with the queued question, if any."""
    att = st.session_state.pending_attach
    st.session_state.pending_attach = None
    return att


def _progress_reporter(status, lang: str):
    """Turn the pipeline's stages into the steps shown while an answer is prepared."""
    docs, _ = corpus_stats()

    def report(step: str, info: dict) -> None:
        label = T[lang][f"step_{step}"].format(docs=docs or "", n=info.get("passages", 0),
                                                name=info.get("name", ""))
        status.update(label=label)
        status.markdown(f"- {label}")
    return report


def _resolve_upload(upload, status, lang: str) -> tuple[bool, attachments.Attachment | None]:
    """
    Read an image attached to this question, showing it as a progress step.
    Documents were read when the message was sent and pass straight through.
    """
    if not isinstance(upload, attachments.PendingFile):
        return True, upload
    label = T[lang]["step_image"]
    status.update(label=label)
    status.markdown(f"- {label}")
    try:
        return True, attachments.read(upload.name, upload.data)
    except attachments.AttachmentError as err:
        status.update(label=T[lang]["step_failed"], state="error")
        st.warning(T[lang][f"attach_{err.code}"].format(name=err.name))
        return False, None


@st.cache_resource(show_spinner=False)
def _warm_vision() -> bool:
    """Start loading the image reader once per server, in the background."""
    if config.VISION_ENABLED:
        import vision
        vision.warm_up()
    return True


def _file_kind(attachment: attachments.Attachment | None) -> str | None:
    """For the usage records: the attachment's type only, never its name or text."""
    return Path(attachment.name).suffix.lower().lstrip(".") if attachment else None


# ── Single jurisdiction: a conversation ──────────────────────────────────
def _run_single(rag: HealdarRAG, q: str, lang: str,
                new_attachment: attachments.Attachment | None = None) -> bool:
    """
    Ask one question as the next turn of the conversation. A document attached
    to any turn stays with the chat, so follow-ups can still refer to it.
    """
    record_query()
    jx = st.session_state.last_jx
    conv = st.session_state.active_conv
    status = st.status(T[lang]["step_start"], expanded=False)
    t0 = _time.perf_counter()
    ok, new_attachment = _resolve_upload(new_attachment, status, lang)
    if not ok:
        return False
    attachment = new_attachment or st.session_state.conv_attach.get(conv)
    try:
        result = rag.ask(q, jurisdiction=jx, history=build_history_context(current_thread()),
                         progress=_progress_reporter(status, lang), attachment=attachment)
    except HealdarError as exc:
        status.update(label=T[lang]["step_failed"], state="error")
        show_error(exc, lang)
        return False
    secs = _time.perf_counter() - t0
    status.update(label=T[lang]["step_done"].format(s=secs), state="complete")
    qid = _analytics.log_query(q, lang, "single", jurisdiction=jx,
                               response_ms=int(secs * 1000), no_context=result.no_context,
                               attachment=_file_kind(new_attachment))
    if new_attachment is not None:
        st.session_state.conv_attach[conv] = new_attachment
    st.session_state.chat_history.append(
        {"question": q, "mode": "single", "lang": lang, "jurisdiction": jx, "result": result,
         "conv": conv, "qid": qid, "ts": _time.time(),
         "attachment": new_attachment.name if new_attachment else ""})
    save_session(st.session_state.chat_history)
    return True


def render_thread(rag: HealdarRAG, lang: str) -> None:
    """The open chat: every turn on the page, the message box pinned below."""
    thread = current_thread()
    pending = _take_pending(lang)
    if not thread and not pending:
        render_home(lang)
        return

    render_composer(lang, T[lang]["followup_placeholder" if thread else "chat_placeholder"])
    _, mid, _ = st.columns([1, 6, 1])
    with mid:
        for i, entry in enumerate(thread):
            e_lang = entry.get("lang", lang)
            render_question_bubble(entry["question"], lang, understood_as(entry["result"]),
                                   entry.get("attachment", ""))
            render_answer(entry["result"], entry["jurisdiction"], e_lang, card_id=f"t{i}",
                          entry=entry)

        if pending:
            new_attachment = _take_attachment()
            render_question_bubble(pending, lang,
                                   attachment=new_attachment.name if new_attachment else "")
            if _run_single(rag, pending, lang, new_attachment):
                st.session_state.scroll_latest = True
                st.rerun()
        else:
            last = thread[-1]["result"]
            followups = getattr(last, "followups", None) or []
            if followups and not last.no_context:
                with st.container(key="hd_followups"):
                    for j, fu in enumerate(followups):
                        st.button(fu, key=f"fu_{len(thread)}_{j}", icon=":material/arrow_forward:",
                                  on_click=_ask_starter, args=(fu,))

    if st.session_state.scroll_latest:
        st.session_state.scroll_latest = False
        st.html(_SCROLL_JS, unsafe_allow_javascript=True)


# ── Comparison: one question, two jurisdictions ─────────────────────────
def _last_compare_entry() -> dict | None:
    """The latest comparison in the current chat."""
    hist = st.session_state.chat_history
    for idx in range(len(hist) - 1, st.session_state.get("cmp_from", 0) - 1, -1):
        if hist[idx].get("mode") == "compare":
            return hist[idx]
    return None


def _run_compare(rag: HealdarRAG, q: str, lang: str,
                 attachment: attachments.Attachment | None = None) -> bool:
    record_query()
    jx_l, jx_r = st.session_state.last_jx_l, st.session_state.last_jx_r
    status = st.status(T[lang]["step_compare"], expanded=False)
    t0 = _time.perf_counter()
    ok, attachment = _resolve_upload(attachment, status, lang)
    if not ok:
        return False
    try:
        # Both sides run concurrently — sequentially this was up to eight
        # Groq calls in Arabic.
        res_l, res_r = rag.ask_many([(q, jx_l), (q, jx_r)], attachment=attachment)
    except HealdarError as exc:
        status.update(label=T[lang]["step_failed"], state="error")
        show_error(exc, lang)
        return False
    secs = _time.perf_counter() - t0
    status.update(label=T[lang]["step_done"].format(s=secs), state="complete")
    _analytics.log_query(q, lang, "compare", jx_left=jx_l, jx_right=jx_r,
                         response_ms=int(secs * 1000),
                         no_context=res_l.no_context and res_r.no_context,
                         attachment=_file_kind(attachment))
    st.session_state.cmp_attach = attachment
    st.session_state.chat_history.append(
        {"question": q, "mode": "compare", "lang": lang, "ts": _time.time(),
         "attachment": attachment.name if attachment else "",
         "jx_l": jx_l, "jx_r": jx_r, "result_l": res_l, "result_r": res_r})
    save_session(st.session_state.chat_history)
    return True


def _requery_compare(rag: HealdarRAG, lang: str) -> None:
    """Re-ask the last comparison for whichever side's jurisdiction changed."""
    last = _last_compare_entry()
    if last is None or throttle_exceeded():
        return
    jx_l, jx_r = st.session_state.last_jx_l, st.session_state.last_jx_r
    changed = [(side, jx) for side, jx in (("l", jx_l), ("r", jx_r)) if jx != last[f"jx_{side}"]]
    if not changed:
        return
    record_query()
    status = st.status(T[lang]["step_compare"], expanded=False)
    try:
        answers = rag.ask_many([(last["question"], jx) for _, jx in changed],
                               attachment=st.session_state.cmp_attach)
    except HealdarError as exc:
        status.update(label=T[lang]["step_failed"], state="error")
        show_error(exc, lang)
        return
    status.update(label=T[lang]["step_done"].format(s=0), state="complete")
    for (side, jx), answer in zip(changed, answers, strict=True):
        last[f"result_{side}"], last[f"jx_{side}"] = answer, jx


def render_compare_entry(entry: dict, lang: str) -> None:
    e_lang = entry.get("lang", lang)
    _, mid, _ = st.columns([1, 6, 1])
    with mid:
        render_question_bubble(entry["question"], lang, attachment=entry.get("attachment", ""))
    col_l, col_r = st.columns(2, gap="large")
    with col_l:
        render_answer(entry["result_l"], entry["jx_l"], e_lang, card_id="left")
    with col_r:
        render_answer(entry["result_r"], entry["jx_r"], e_lang, card_id="right")


def render_compare(rag: HealdarRAG, lang: str) -> None:
    pending = _take_pending(lang)
    if not pending:
        _requery_compare(rag, lang)
    last = _last_compare_entry()
    if last is None and not pending:
        render_home(lang)
        return
    render_composer(lang, T[lang]["chat_placeholder"])
    if last is not None:
        render_compare_entry(last, lang)
    if pending:
        new_attachment = _take_attachment()
        _, mid, _ = st.columns([1, 6, 1])
        with mid:
            render_question_bubble(pending, lang,
                                   attachment=new_attachment.name if new_attachment else "")
        if _run_compare(rag, pending, lang, new_attachment):
            st.session_state.scroll_latest = True
            st.rerun()
    if st.session_state.scroll_latest:
        st.session_state.scroll_latest = False
        st.html(_SCROLL_JS, unsafe_allow_javascript=True)


def render_history_entry(entry: dict, lang: str) -> None:
    """A past comparison opened from the sidebar, with a way back."""
    render_composer(lang, T[lang]["chat_placeholder"])
    _, mid, _ = st.columns([1, 6, 1])
    with mid:
        st.button(T[lang]["back_to_thread"], type="tertiary", on_click=_back_to_thread)
    if entry.get("mode") != "single":
        render_compare_entry(entry, lang)
        return
    e_lang = entry.get("lang", lang)
    _, mid, _ = st.columns([1, 6, 1])
    with mid:
        render_question_bubble(entry["question"], lang, understood_as(entry["result"]),
                               entry.get("attachment", ""))
        render_answer(entry["result"], entry["jurisdiction"], e_lang, card_id="hist")


def main() -> None:
    st.set_page_config(
        page_title="Healdar — Health AI Regulatory Navigator",
        page_icon=str(FAVICON) if FAVICON.exists() else None,
        layout="wide",
        initial_sidebar_state="expanded",
    )
    # The owner's usage page, at ?stats. Needs no index or language model.
    if "stats" in st.query_params:
        stats_page.render()
        return

    init_state()
    inject_css()
    _analytics.init_db()

    lang = st.session_state.lang
    render_sidebar(lang)

    # A missing API key, a retired model or a corrupt index used to surface as
    # a raw Python traceback. Show a readable card instead.
    try:
        with st.spinner(T[lang]["loading_index"]):
            rag = load_rag(_RAG_VERSION)
    except Exception as exc:
        render_unavailable(exc, lang)
        return
    _warm_vision()

    hist = st.session_state.chat_history
    sel = st.session_state.selected_hist_idx
    if sel is not None and 0 <= sel < len(hist):
        render_history_entry(hist[sel], lang)
    elif st.session_state.compare:
        render_compare(rag, lang)
    else:
        render_thread(rag, lang)


if __name__ == "__main__":
    main()
