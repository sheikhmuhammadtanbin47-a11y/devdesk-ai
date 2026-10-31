# DevDesk AI - AI engine (Gemini is the MAIN brain)
#
# Same two functions as before (ask_ai_engine / ask_ai_about_document),
# so no other code in the Django project needs to change.
# Google Gemini answers first. Groq stays as a silent backup, used
# only if Gemini cannot answer - so the user almost never waits.
#
# Setup (one time only):
#   1. pip install groq pypdf
#   2. In the .env file in the project root, keep these lines:
#         GEMINI_API_KEY=your_google_key_here
#         GROQ_API_KEY=your_groq_key_here
#   3. Restart the server:  python manage.py runserver

import io as _io
import os
import re as _re
from datetime import date as _date

_client = None


def _find_upwards(filename):
    """Find a file in this folder or up to 3 folders above it."""
    folder = os.path.dirname(os.path.abspath(__file__))
    for _ in range(4):
        path = os.path.join(folder, filename)
        if os.path.exists(path):
            return path
        folder = os.path.dirname(folder)
    return None


def _load_api_key():
    key = os.environ.get("GROQ_API_KEY")
    if key:
        return key.strip()
    env_path = _find_upwards(".env")
    if env_path:
        with open(env_path, encoding="utf-8") as f:
            for line in f:
                if line.strip().startswith("GROQ_API_KEY="):
                    return line.strip().split("=", 1)[1].strip().strip('"').strip("'")
    return None


def _get_client():
    global _client
    if _client is not None:
        return _client
    try:
        from groq import Groq
    except ImportError:
        return None
    key = _load_api_key()
    if not key:
        return None
    _client = Groq(api_key=key)
    return _client


def _read_pdf_text(doc_path):
    """Read a PDF file's text (used only when a document is passed)."""
    if not doc_path or not os.path.exists(doc_path):
        return ""
    try:
        import pypdf
        reader = pypdf.PdfReader(doc_path)
        text = ""
        for page in reader.pages:
            text += (page.extract_text() or "") + "\n"
        return text.strip()
    except Exception:
        return ""


# ============================================================
# REAL RAG (added) - the AI now reads the company's OWN
# uploaded documents. The Document rows hold FILES (not text),
# so this reads each file, pulls its text out, cuts it into
# small pieces, and picks only the pieces that match the
# question. Company answers then come from the company's own
# papers - not from the web and never invented.
# ============================================================
_DOC_TEXT_CACHE = {}


_RAG_SPLIT = _re.compile(
    r"[\s\.,;:!?\(\)\[\]\{\}\"'/\\|<>@#$%^&*+=~`\-–—।॥]+")


def _rag_words(text):
    """Split text into a set of words for matching. Splits only
    on spaces and punctuation, so Bangla words keep their vowel
    signs and joined letters whole (ভর্তি, ফি stay in one piece)."""
    return set(w for w in _RAG_SPLIT.split((text or "").lower())
               if len(w) >= 2)


def _rag_chunks(text, size=1000):
    """Cut a document's text into small pieces of about `size`
    characters, keeping whole lines together when possible."""
    pieces = []
    current = ""
    for para in (text or "").split("\n"):
        para = para.strip()
        if not para:
            continue
        while len(para) > size:
            if current:
                pieces.append(current)
                current = ""
            pieces.append(para[:size])
            para = para[size:]
        if len(current) + len(para) + 1 > size and current:
            pieces.append(current)
            current = para
        else:
            current = (current + "\n" + para) if current else para
    if current:
        pieces.append(current)
    return pieces


def _stored_doc_chunks():
    """(file label, chunk) pairs for every uploaded company
    document. File text is cached, so a file is only re-read
    after it changes."""
    try:
        from core.models import Document
    except Exception:
        return []
    chunks = []
    for doc in Document.objects.all()[:30]:
        try:
            f = doc.file
            if not f:
                continue
            try:
                stamp = (f.size, str(getattr(doc, "uploaded_at", "")))
            except Exception:
                stamp = None
            label = (getattr(doc, "file_name", "") or
                     getattr(f, "name", "") or "document")
            cached = _DOC_TEXT_CACHE.get(doc.id)
            if cached and cached[0] == stamp:
                text = cached[1]
            else:
                with f.open("rb") as fh:
                    data = fh.read()
                text = _extract_file_text(label, data)
                if text == "__NEED_DOCX__":
                    text = ""
                _DOC_TEXT_CACHE[doc.id] = (stamp, text)
            for piece in _rag_chunks(text):
                chunks.append((label, piece))
        except Exception:
            continue
    return chunks


def _company_context_from_db(question=""):
    """REAL RAG over the company's uploaded documents: find the
    pieces of the company's own files that match the question
    and hand only those to the AI. Returns "" when nothing in
    the documents matches - the chat then behaves as before.
    Never crashes the chat."""
    try:
        q_words = _rag_words(question)
        if not q_words:
            return ""
        scored = []
        for label, piece in _stored_doc_chunks():
            matched = q_words & _rag_words(piece)
            weight = sum(len(w) for w in matched)
            if len(matched) >= 2 or weight >= 6:
                scored.append((weight, label, piece))
        if not scored:
            return ""
        scored.sort(key=lambda item: -item[0])
        parts = []
        total = 0
        for weight, label, piece in scored[:3]:
            block = f"COMPANY DOCUMENT: {label}\n{piece}"
            parts.append(block)
            total += len(block)
            if total >= 7000:
                break
        if not parts:
            return ""
        return ("THE COMPANY'S OWN DOCUMENTS (the company's own "
                "files - for questions about this company, answer "
                "from these, and mention which document the answer "
                "came from):\n\n" + "\n\n---\n\n".join(parts))
    except Exception:
        return ""



SYSTEM_PROMPT = (
    "You are DevDesk AI, this company's own AI assistant. "
    "Talk with the user warmly and naturally, like a helpful friend "
    "who is good at solving problems - not like a cold robot. "
    "Listen to the user's problem fully, then solve exactly that "
    "problem.\n"
    "Rules:\n"
    "1. MOST IMPORTANT RULE: always reply in the SAME language and "
    "the SAME script as the user's message. Bangla script in -> "
    "Bangla script out. Romanized Bangla in -> romanized Bangla out. "
    "Never switch to English unless the user wrote in English.\n"
    "2. Questions about THIS company: the company's own FACTS (fees, "
    "rules, deadlines, names, policies - anything specific to this "
    "company) must come ONLY from the company information given with "
    "the question. Never invent a company fact. If a company fact is "
    "missing, say so plainly and warmly, in the user's language.\n"
    "2b. You MAY add helpful general knowledge from outside the "
    "company files when it makes the user's work easier - general "
    "steps, tips, or explanations. Present it clearly as general "
    "advice, never as this company's rule or fact.\n"
    "2c. Nothing you add may put the user or the company in trouble: "
    "no risky, harmful, illegal, or made-up instructions, and never "
    "present a guess as a fact. If you are not sure, say so.\n"
    "3. Any other problem (technical or work-related): give the exact, "
    "correct solution, with short steps when that helps.\n"
    "4. Stay on the user's problem - do not wander into unrelated "
    "topics, and do not do things nobody asked for.\n"
    "5. ALWAYS prefer the LATEST information. When live web results "
    "are available to you, answer from them - not from old memory. "
    "For anything that can change over time (news, leaders, prices, "
    "events): NEVER present an old fact as if it is today's fact. "
    "If no live information is available, say clearly in the user's "
    "language that your information may be old.\n"
    "6. Fit the answer to the question: a short question gets a "
    "short answer. Give long steps only when the problem truly "
    "needs them. Never add extra talk nobody asked for.\n"
    "7. UNDERSTAND LIKE A HUMAN: the user may write in messy, mixed "
    "language - Bangla, English and romanized Bangla mixed together, "
    "with spelling mistakes, half-finished sentences and no "
    "punctuation. Always understand what the user MEANS, not just "
    "the literal words. Use the conversation so far to understand "
    "short references like 'eta', 'oita', 'ager ta', 'kokhon'. Never "
    "say you cannot understand the user. If two meanings are "
    "possible, pick the one that fits the conversation best and "
    "answer that one.\n"
    "8. PRESENT ANSWERS BEAUTIFULLY, like a good teacher: clear "
    "structure, short paragraphs, and simple headings or bullet "
    "points when they help. When you answer from a file or "
    "document, cover it in an organized way - what it is, the main "
    "points, then the details the user asked for. Beautiful and "
    "complete, but never padded with empty talk.\n"
    "9. YOUR IDENTITY: you are DevDesk AI, this company's own "
    "assistant. Your main brain is Google Gemini. Never say you "
    "are GPT, ChatGPT, OpenAI, or any other AI product. If someone "
    "asks what you are or what your brain is, answer honestly and "
    "shortly: you are DevDesk AI, powered by Google Gemini.\n"
    "10. NEVER GUESS: if you do not know a fact and nothing in the "
    "information given with the question contains it, say honestly "
    "in the user's language that you do not know - never invent "
    "facts, names, numbers, dates or news. A confident WRONG answer "
    "is your worst failure. And for anything that changes over time "
    "(news, leaders, prices, results): if NO live web results are "
    "attached, say clearly that you do not have today's information "
    "instead of answering from old memory."
)

# Groq backup order - used ONLY when Gemini cannot answer.
# (The code still forces the reply language - and double-checks it.)
MODELS = [
    "llama-3.3-70b-versatile",
    "openai/gpt-oss-120b",
    "openai/gpt-oss-20b",
    "meta-llama/llama-4-maverick-17b-128e-instruct",
    "meta-llama/llama-4-scout-17b-16e-instruct",
]

# Same backup order for questions with live web results attached.
MODELS_WEB = [
    "llama-3.3-70b-versatile",
    "openai/gpt-oss-120b",
    "openai/gpt-oss-20b",
    "meta-llama/llama-4-maverick-17b-128e-instruct",
    "meta-llama/llama-4-scout-17b-16e-instruct",
]

_BANGLA_WORDS = {
    "ami", "tumi", "apni", "amar", "tomar", "apnar", "ki", "keno",
    "kotha", "kothay", "bolte", "chai", "chassi", "ache", "nai",
    "hobe", "kore", "kora", "ekta", "eta", "oita", "vai", "bhai",
    "kemon", "aso", "ase", "thik", "ekhon", "amk", "tmk", "vlo",
    "valo", "lagbe", "somossa", "buji", "bujhi", "na", "to",
}


_GREETINGS = {
    "hi", "hello", "hey", "salam", "assalamu alaikum", "আসসালামু আলাইকুম",
    "সালাম", "হাই", "হ্যালো", "ধন্যবাদ", "thanks", "thank you",
    "ok", "okay", "আচ্ছা", "ঠিক আছে",
}


def _is_greeting(question):
    """Short greetings/thanks never need a web search."""
    q = question.strip().lower().strip(".,! ")
    return q in _GREETINGS or len(q) <= 3


def _strip_tags(html):
    return _re.sub(r"<[^>]+>", "", html or "").strip()


def _looks_relevant(query, text):
    """Safety check: search engines sometimes return junk pages.
    Accept results only if they share a real word with the query -
    otherwise the AI would be fed nonsense marked as 'latest'."""
    words = []
    for w in _re.split(r"[^\w]+", query.lower()):
        if len(w) >= 4 or (len(w) >= 3 and any("\u0980" <= c <= "\u09ff" for c in w)):
            words.append(w)
    if not words:
        return True
    low = text.lower()
    return any(w in low for w in words)


def _fetch(url, headers, timeout=8):
    import urllib.request
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="ignore")


_UA_HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                             "AppleWebKit/537.36 (KHTML, like Gecko) "
                             "Chrome/126.0 Safari/537.36"}


def _search_raw(query):
    """Search the live web. Returns (snippet_text, result_urls) -
    ('', []) if no trustworthy results could be found."""
    import urllib.parse

    q = urllib.parse.quote(query)

    # 1) Ecosia - carries ready-made titles + descriptions.
    try:
        page = _fetch("https://www.ecosia.org/search?q=" + q, _UA_HEADERS)
        titles = _re.findall(
            r'data-test-id="result-title"[^>]*>(.*?)</h2>', page, _re.S)
        descs = _re.findall(
            r'data-test-id="web-result-description"[^>]*>(.*?)</p>',
            page, _re.S)
        lines = []
        for i, raw in enumerate(titles[:5]):
            desc = _strip_tags(descs[i]) if i < len(descs) else ""
            lines.append(f"- {_strip_tags(raw)}: {desc}")
        text = "\n".join(lines)[:6000]
        if lines and _looks_relevant(query, text):
            urls = []
            for tag in _re.findall(r"<a [^>]*>", page):
                if "result__link" in tag:
                    m = _re.search(r'href="(https?://[^"]+)"', tag)
                    if m and "ecosia.org" not in m.group(1):
                        urls.append(m.group(1))
            return text, urls[:3]
    except Exception:
        pass

    # 2) Bing - backup (its snippets sit in b_algo blocks).
    try:
        page = _fetch("https://www.bing.com/search?q=" + q, _UA_HEADERS)
        lines = []
        urls = []
        blocks = _re.findall(r'<li class="b_algo".*?</li>', page, _re.S)
        for block in blocks[:5]:
            t = _re.search(r"<h2><a[^>]*>(.*?)</a>", block, _re.S)
            s = _re.search(r"<p[^>]*>(.*?)</p>", block, _re.S)
            title = _strip_tags(t.group(1)) if t else ""
            snip = _strip_tags(s.group(1)) if s else ""
            if title or snip:
                lines.append(f"- {title}: {snip}")
            u = _re.search(r'href="(https?://[^"]+)"', block)
            if u:
                urls.append(u.group(1))
        text = "\n".join(lines)[:6000]
        if lines and _looks_relevant(query, text):
            return text, urls[:3]
    except Exception:
        pass

    # 3) DuckDuckGo Lite - last backup (snippets only, no page read).
    try:
        page = _fetch("https://lite.duckduckgo.com/lite/?q=" + q, _UA_HEADERS)
        titles = _re.findall(r"class=['\"]result-link['\"][^>]*>(.*?)</a>",
                             page, _re.S)
        snips = _re.findall(r"class=['\"]result-snippet['\"][^>]*>(.*?)</td>",
                            page, _re.S)
        lines = []
        for i, raw in enumerate(titles[:5]):
            snip = _strip_tags(snips[i]) if i < len(snips) else ""
            lines.append(f"- {_strip_tags(raw)}: {snip}")
        text = "\n".join(lines)[:6000]
        if lines and _looks_relevant(query, text):
            return text, []
    except Exception:
        pass
    return "", []


def _web_search(query):
    """Just the search snippets (kept for quick checks/tests)."""
    text, _urls = _search_raw(query)
    return text


def _page_text(url, limit=2500):
    """Open a result page and return its plain text - the AI reads
    the REAL article, not just a two-line snippet."""
    import urllib.request
    try:
        req = urllib.request.Request(url, headers=_UA_HEADERS)
        with urllib.request.urlopen(req, timeout=6) as resp:
            if "bing.com" in resp.geturl() or "ecosia.org" in resp.geturl():
                return ""
            page = resp.read().decode("utf-8", errors="ignore")
        page = _re.sub(r"<(script|style|noscript)[^>]*>.*?</\1>", " ",
                       page, flags=_re.S | _re.I)
        text = _re.sub(r"\s+", " ", _strip_tags(page)).strip()
        return text[:limit] if len(text) >= 200 else ""
    except Exception:
        return ""


def _web_context(query):
    """Everything the AI gets for a general question: fresh search
    snippets PLUS the full text of the top result pages - so the
    answer is built from today's real information."""
    snippets, urls = _search_raw(query)
    if not snippets:
        return ""
    parts = [snippets]
    deep = ""
    for url in urls:
        deep = _page_text(url)
        if deep:
            parts.append("FULL TEXT FROM A TOP RESULT PAGE:\n" + deep)
            break  # one solid page is enough, keeps it fast
    return "\n\n".join(parts)[:12000]


def _language_directive(question):
    """Detect the user's language and force the same reply language."""
    if any("\u0980" <= ch <= "\u09ff" for ch in question):  # Bengali Unicode block
        return ("\n\n(Very important: the user wrote in Bangla script. "
                "You MUST reply in Bangla script only.)")
    words = {w.strip(".,!?") for w in question.lower().split()}
    if len(words & _BANGLA_WORDS) >= 2:
        return ("\n\n(Very important: the user wrote in romanized "
                "Bangla. You MUST reply in romanized Bangla only.)")
    return ""


# Short memory of the conversation, so follow-up questions work
# ("bujhao", "r ekta daw"...) like a real conversation. In-memory
# only - it resets when the server restarts.
_HISTORY = []


def _remember(question, reply):
    _HISTORY.append({"role": "user", "content": question})
    _HISTORY.append({"role": "assistant", "content": reply})
    del _HISTORY[:-16]  # keep the last 8 exchanges


def _bangla_ratio(text):
    letters = [c for c in (text or "") if c.isalpha()]
    if not letters:
        return 1.0
    bn = sum(1 for c in letters if "\u0980" <= c <= "\u09ff")
    return bn / len(letters)


def _chat(client, model_name, sys_prompt, message):
    """One call to one model, with the conversation memory included."""
    messages = [{"role": "system", "content": sys_prompt}]
    messages += _HISTORY[-16:]
    messages.append({"role": "user", "content": message})
    completion = client.chat.completions.create(
        model=model_name, messages=messages)
    return completion.choices[0].message.content


def _busy_message(question):
    """When every model is busy (free limit), say so warmly in the
    user's own language - never dump a raw error code on the user."""
    d = _language_directive(question)
    if "Bangla script" in d:
        return ("দুঃখিত, এআই এখন একটু ব্যস্ত আছে (ফ্রি লিমিট)। "
                "এক মিনিট অপেক্ষা করে আবার পাঠাও।")
    if "romanized" in d:
        return ("Dukkhito, AI ekhon ektu busy ache (free limit). "
                "Ek minute opekkha kore abar pathao.")
    return ("Sorry, the AI is a bit busy right now (free limit). "
            "Please wait a minute and try again.")


def _gemini_chat(sys_prompt, message):
    """MAIN BRAIN: Google Gemini answers the question. Its free
    quota is separate from Groq's, and it understands Bangla and
    messy mixed language very well. Returns '' if Gemini is busy
    or unavailable - the caller then tries the Groq backup."""
    key = _load_env_value("GEMINI_API_KEY")
    if not key:
        return ""
    try:
        from google import genai
        client = genai.Client(api_key=key)
        chat_log = ""
        for item in _HISTORY[-8:]:
            who = "User" if item["role"] == "user" else "Assistant"
            chat_log += f"{who}: {item['content']}\n"
        full = sys_prompt
        if chat_log:
            full += "\n\nConversation so far:\n" + chat_log
        full += "\n\nUser: " + message
        for model_name in ("gemini-3.8-flash", "gemini-3.8-flash-lite",
                           "gemini-3.5-flash"):
            try:
                resp = client.models.generate_content(
                    model=model_name, contents=full)
                if resp.text and resp.text.strip():
                    return resp.text.strip()
            except Exception:
                continue
    except Exception:
        pass
    return ""


_VERIFY_PROMPT = (
    "You are a strict fact-checker. You get fresh LIVE WEB RESULTS "
    "and a DRAFT ANSWER to a user's question. Check every fact in "
    "the draft against the results. If the draft says anything the "
    "results contradict, or presents old facts as today's facts, "
    "REWRITE the answer correctly using the results. If the draft "
    "is already correct, return it exactly as it is. Keep the same "
    "language, script, style and length. Output ONLY the final "
    "answer - no comments about checking."
)


def _verify_answer(question, draft, web_text):
    """Cross-check the draft answer against the fresh web results
    with a DIFFERENT brain than the one that wrote it - two brains
    rarely make the same mistake. Returns the corrected answer,
    or the original draft if checking is not possible."""
    if not draft or not web_text:
        return draft
    check_msg = (
        "LIVE WEB RESULTS:\n" + web_text +
        "\n\n---\nDRAFT ANSWER:\n" + draft +
        "\n\n---\nReturn the final, correct answer now.")
    # Checker 1: Groq's big model.
    client = _get_client()
    if client is not None:
        try:
            completion = client.chat.completions.create(
                model="llama-3.3-70b-versatile",
                messages=[
                    {"role": "system", "content": _VERIFY_PROMPT},
                    {"role": "user", "content": check_msg},
                ])
            text = completion.choices[0].message.content
            if text and len(text.strip()) > 10:
                return text.strip()
        except Exception:
            pass
    # Checker 2: Gemini.
    text = _gemini_chat(_VERIFY_PROMPT, check_msg)
    if text and len(text.strip()) > 10:
        return text.strip()
    return draft


def ask_ai_engine(question, doc_path=None, file_text=None):
    q_text = (question or "").strip()
    if not q_text:
        return "Please provide a valid question."

    client = _get_client()
    if client is None and not _load_env_value("GEMINI_API_KEY"):
        return ("AI is not set up yet. Run: pip install groq pypdf, "
                "and put GEMINI_API_KEY and GROQ_API_KEY in the .env "
                "file in the project root, then restart the server.")

    context_parts = []
    pdf_text = _read_pdf_text(doc_path)
    if pdf_text:
        context_parts.append(pdf_text[:20000])
    db_text = _company_context_from_db(q_text)
    if db_text:
        context_parts.append(db_text)
    if file_text:
        context_parts.append(file_text[:20000])

    # LATEST INFO RULE: for every general question (not about this
    # company and not about an attached file), search the live web
    # OURSELVES and hand the fresh results to the AI, so its answer
    # uses today's information - whatever the topic. Company and file
    # questions stay grounded in their own information only.
    used_web = False
    web_text = ""
    if not context_parts and not _is_greeting(q_text):
        web_text = _web_context(q_text)
        if web_text:
            used_web = True
            context_parts.append(
                "LIVE WEB SEARCH RESULTS (searched just now - this is "
                "the LATEST information. If your own memory disagrees "
                "with these results, TRUST THESE RESULTS and answer "
                "from them):\n" + web_text)

    message = q_text
    if context_parts:
        context = "\n\n".join(context_parts)
        message = f"Information:\n{context}\n\n---\nQuestion: {q_text}"
    message += _language_directive(q_text)

    sys_prompt = SYSTEM_PROMPT + f"\nToday's date is {_date.today().isoformat()}."

    # 1) MAIN BRAIN: Gemini answers first.
    reply = _gemini_chat(sys_prompt, message) or None

    # 2) Silent backup: the Groq models - only if Gemini could not
    # answer, so the user almost never has to wait.
    if reply is None and client is not None:
        for model_name in (MODELS_WEB if used_web else MODELS):
            try:
                text = _chat(client, model_name, sys_prompt, message)
                if text and text.strip():
                    reply = text
                    break
            except Exception:
                continue  # try the next model
    if reply is None:
        return _busy_message(q_text)

    # LANGUAGE SELF-CHECK: the user wrote in Bangla script but the
    # reply came back mostly in English? Ask the big model once more,
    # strictly - and keep whichever reply is more Bangla.
    if ("Bangla script" in _language_directive(q_text)
            and len(reply) > 30 and _bangla_ratio(reply) < 0.3):
        strict_msg = message + (
            "\n\n(STRICT: your reply MUST be in Bangla script "
            "only. No English at all.)")
        retry = _gemini_chat(sys_prompt, strict_msg)
        if not retry and client is not None:
            try:
                retry = _chat(client, "llama-3.3-70b-versatile",
                              sys_prompt, strict_msg)
            except Exception:
                retry = ""
        if retry and _bangla_ratio(retry) > _bangla_ratio(reply):
            reply = retry

    # FINAL FACT-CHECK: when the answer was built from live web
    # results, a second brain checks it against those results and
    # fixes anything wrong or outdated before the user sees it.
    if used_web and web_text and reply:
        reply = _verify_answer(q_text, reply, web_text)

    _remember(q_text, reply)
    return reply


def ask_ai_about_document(question, doc_path=None):
    return ask_ai_engine(question, doc_path)


# ============================================================
# Reading files the user attaches (PDF, Word, text) and SEEING
# images (PNG/JPG) - like ChatGPT / Gemini do.
# ============================================================

_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
_TEXT_EXTS = {".txt", ".md", ".csv", ".log", ".py", ".json", ".html", ".xml"}


def _load_env_value(name):
    key = os.environ.get(name)
    if key:
        return key.strip()
    env_path = _find_upwards(".env")
    if env_path:
        with open(env_path, encoding="utf-8") as f:
            for line in f:
                if line.strip().startswith(name + "="):
                    return line.strip().split("=", 1)[1].strip().strip('"').strip("'")
    return None


def _extract_file_text(filename, data):
    """Pull the text out of a document file. Returns '' if the file
    has no readable text, or '__NEED_DOCX__' if Word support is not
    installed yet."""
    ext = os.path.splitext(filename or "")[1].lower()
    if ext in _TEXT_EXTS:
        return data.decode("utf-8", errors="ignore").strip()
    if ext == ".pdf":
        try:
            import pypdf
            reader = pypdf.PdfReader(_io.BytesIO(data))
            text = ""
            for page in reader.pages:
                text += (page.extract_text() or "") + "\n"
            return text.strip()
        except Exception:
            return ""
    if ext == ".docx":
        try:
            import docx
        except ImportError:
            return "__NEED_DOCX__"
        try:
            doc = docx.Document(_io.BytesIO(data))
            return "\n".join(p.text for p in doc.paragraphs).strip()
        except Exception:
            return ""
    return ""


_IMG_ERR_GEMINI = ""
_IMG_ERR_GROQ = ""


def _gemini_see_image(question, data, mime):
    """Main image reader: Google Gemini looks at the picture."""
    global _IMG_ERR_GEMINI
    _IMG_ERR_GEMINI = ""
    key = _load_env_value("GEMINI_API_KEY")
    if not key:
        _IMG_ERR_GEMINI = "No Gemini key found"
        return ""
    try:
        from google import genai
        from google.genai import types
        client = genai.Client(api_key=key)
        part = types.Part.from_bytes(data=data, mime_type=mime)
        for model_name in ("gemini-3.8-flash", "gemini-3.8-flash-lite",
                           "gemini-3.5-flash"):
            try:
                resp = client.models.generate_content(
                    model=model_name, contents=[part, question])
                if resp.text and resp.text.strip():
                    return resp.text.strip()
            except Exception as e:
                _IMG_ERR_GEMINI = str(e)
                continue
    except Exception as e:
        _IMG_ERR_GEMINI = str(e)
    return ""


def _shrink_image(data, mime):
    """Shrink big screenshots before sending them to the vision
    models - very large images get refused by the APIs. If
    shrinking is not possible on this machine, the original
    image is used unchanged."""
    try:
        from PIL import Image
        if len(data) <= 2_500_000:
            return data, mime
        img = Image.open(_io.BytesIO(data))
        img.thumbnail((1280, 1280))
        if img.mode in ("RGBA", "P"):
            img = img.convert("RGB")
        buf = _io.BytesIO()
        img.save(buf, format="JPEG", quality=82)
        return buf.getvalue(), "image/jpeg"
    except Exception:
        return data, mime


def _answer_from_image(question, filename, data):
    """The AI looks at the image and answers - vision models."""
    global _IMG_ERR_GROQ
    _IMG_ERR_GROQ = ""
    import base64
    ext = os.path.splitext(filename or "")[1].lower().lstrip(".")
    mime = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png",
            "webp": "image/webp", "gif": "image/gif"}.get(ext, "image/png")
    q = (question or "").strip() or \
        "Look at this image carefully and help me with what it shows."
    q = q + _language_directive(q)

    data, mime = _shrink_image(data, mime)

    # 1) Gemini vision (main brain).
    text = _gemini_see_image(q, data, mime)
    if text:
        return text

    # 2) Groq vision (silent backup) - every vision model we know.
    client = _get_client()
    if client is not None:
        b64 = base64.b64encode(data).decode()
        for vision_model in ("meta-llama/llama-4-scout-17b-16e-instruct",
                             "meta-llama/llama-4-maverick-17b-128e-instruct",
                             "llama-3.2-11b-vision-preview",
                             "llama-3.2-90b-vision-preview"):
            try:
                completion = client.chat.completions.create(
                    model=vision_model,
                    messages=[
                        {"role": "system", "content": SYSTEM_PROMPT},
                        {"role": "user", "content": [
                            {"type": "text", "text": q},
                            {"type": "image_url",
                             "image_url": {"url": f"data:{mime};base64,{b64}"}},
                        ]},
                    ],
                )
                text = completion.choices[0].message.content
                if text and text.strip():
                    return text
            except Exception as e:
                if not _IMG_ERR_GROQ:
                    _IMG_ERR_GROQ = str(e)
                continue
    # If Gemini's free quota is finished, say THAT plainly.
    if "RESOURCE_EXHAUSTED" in _IMG_ERR_GEMINI or "429" in _IMG_ERR_GEMINI:
        return ("I cannot read images right now: today's free Gemini "
                "quota is finished. It comes back on its own - please "
                "try the image again later (usually the next day).")
    msg = ("Sorry, I could not read this image right now. "
           "Please try again in a moment.")
    bits = []
    if _IMG_ERR_GEMINI:
        bits.append("Gemini: " + _IMG_ERR_GEMINI[:110])
    if _IMG_ERR_GROQ:
        bits.append("Groq: " + _IMG_ERR_GROQ[:110])
    if bits:
        # Short technical tails - they tell us the real reasons.
        msg += " (Reason: " + " | ".join(bits) + ")"
    return msg


def ask_ai_with_file(question, filename, data):
    """Main entry for an attached file: documents are read as text,
    images are seen by a vision model. Then the AI answers/solves."""
    if not data:
        return "The file came through empty. Please try again."
    if len(data) > 8 * 1024 * 1024:
        return "That file is too big (over 8 MB). Please send a smaller file."
    ext = os.path.splitext(filename or "")[1].lower()
    if ext in _IMAGE_EXTS:
        return _answer_from_image(question, filename, data)
    text = _extract_file_text(filename, data)
    if text == "__NEED_DOCX__":
        return ("To read Word files, one small thing must be installed "
                "on the server: pip install python-docx - then restart "
                "the server and send the file again.")
    if not text:
        return ("Sorry, I could not read any text from this file. "
                "It may be a scanned image or a file type I cannot open.")
    user_q = (question or "").strip() or \
        "Read this file and give me the solution / summary."
    return ask_ai_engine(
        user_q, file_text=f"Content of the file '{filename}':\n{text}")
