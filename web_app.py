#!/usr/bin/env python3
"""
《论语》智能阅读网站
Features: 篇章阅读、注释弹窗、全文搜索、自动标点断句
Style: Apple minimalist (SF-style typography, #f5f5f7 background)
"""

import json
import re
import os
from pathlib import Path
from flask import Flask, request, jsonify, render_template_string

app = Flask(__name__)
BASE_DIR = Path(__file__).parent
KB_DIR = BASE_DIR / "knowledge_base"

# ── Load knowledge base at startup ──────────────────────────────────────────

def load_json(filename):
    with open(KB_DIR / filename, 'r', encoding='utf-8') as f:
        return json.load(f)

annotations_data = load_json("annotations.json")
search_data = load_json("search_index.json")
punct_data = load_json("punctuation_index.json")
chapter_index = load_json("chapter_index.json")
seg_rules = load_json("segmentation_rules.json")
standard_text = load_json("standard_text.json")

CHAPTERS = annotations_data["chapters"]
SEARCH_ENTRIES = search_data["entries"]
PUNCT_SENTENCES = punct_data["sentences"]

# Build quick lookup maps
verse_lookup = {}  # verse_id -> verse data
for ch in CHAPTERS:
    for v in ch["verses"]:
        verse_lookup[v["id"]] = {
            **v,
            "chapter_name": ch["name"],
            "chapter_title": ch["title_full"]
        }

# Build chapter name -> standard text map
STANDARD_TEXT_MAP = {}
for ch in CHAPTERS:
    name = ch["name"]
    if name in standard_text:
        STANDARD_TEXT_MAP[name] = standard_text[name]

# ── Routes ──────────────────────────────────────────────────────────────────

@app.route('/')
def index():
    return render_template_string(HTML_INDEX, chapters=chapter_index)


@app.route('/chapter/<int:chapter_id>')
def chapter_view(chapter_id):
    if chapter_id < 1 or chapter_id > len(CHAPTERS):
        return "章节不存在", 404

    ch = CHAPTERS[chapter_id - 1]
    prev_id = chapter_id - 1 if chapter_id > 1 else None
    next_id = chapter_id + 1 if chapter_id < len(CHAPTERS) else None

    # Get standard text for this chapter
    std_text = STANDARD_TEXT_MAP.get(ch["name"], "")

    return render_template_string(
        HTML_CHAPTER,
        chapter=ch,
        chapter_id=chapter_id,
        prev_id=prev_id,
        next_id=next_id,
        std_text=std_text
    )


@app.route('/api/verse/<verse_id>')
def api_verse(verse_id):
    """API: Get verse details (original, translation, annotations)."""
    verse = verse_lookup.get(verse_id)
    if not verse:
        return jsonify({"error": "Verse not found"}), 404
    return jsonify(verse)


@app.route('/api/search')
def api_search():
    """API: Full-text search across original, translation, annotations."""
    q = request.args.get('q', '').strip()
    if not q or len(q) < 1:
        return jsonify({"results": [], "query": q})

    results = []
    q_lower = q.lower()

    for entry in SEARCH_ENTRIES:
        score = 0
        full_text = entry["full_text"]

        # Exact match bonus
        if q in full_text:
            score += 100
        if q in entry["original"]:
            score += 50
        if q in entry["translation"]:
            score += 30
        if q in entry["annotation_text"]:
            score += 20

        if score > 0:
            # Extract snippet around the match
            idx = full_text.find(q)
            start = max(0, idx - 30)
            end = min(len(full_text), idx + len(q) + 30)
            snippet = full_text[start:end]
            if start > 0:
                snippet = "..." + snippet
            if end < len(full_text):
                snippet = snippet + "..."

            results.append({
                "verse_id": entry["verse_id"],
                "chapter": entry["chapter"],
                "chapter_title": entry["chapter_title"],
                "original": entry["original"],
                "translation": entry["translation"],
                "snippet": snippet,
                "score": score
            })

    results.sort(key=lambda x: x["score"], reverse=True)
    return jsonify({"results": results[:50], "query": q})


@app.route('/api/punctuate', methods=['POST'])
def api_punctuate():
    """API: Auto-punctuate an unpunctuated Analects text."""
    data = request.get_json()
    text = data.get('text', '').strip() if data else ''

    if not text:
        return jsonify({"error": "No text provided"}), 400

    # Remove all existing punctuation and whitespace
    clean_input = re.sub(r'[，。！？；：、“”‘’「」《》\s]', '', text)

    # Try exact match first
    best_match = None
    best_score = 0

    for sent in PUNCT_SENTENCES:
        clean_ref = sent["clean"]
        if len(clean_ref) < 4:
            continue

        # Exact match
        if clean_input == clean_ref:
            return jsonify({
                "result": sent["punctuated"],
                "confidence": "exact",
                "score": 100
            })

        # Partial match - find longest common substring
        score = longest_common_substring_ratio(clean_input, clean_ref)
        if score > best_score:
            best_score = score
            best_match = sent

    if best_match and best_score > 0.5:
        return jsonify({
            "result": best_match["punctuated"],
            "confidence": "partial",
            "score": round(best_score * 100, 1)
        })

    # Fallback: apply rule-based punctuation
    punctuated = rule_based_punctuation(clean_input)
    return jsonify({
        "result": punctuated,
        "confidence": "rule_based",
        "score": 0
    })


@app.route('/api/standard/<chapter_name>')
def api_standard(chapter_name):
    """API: Get standard punctuated text for a chapter."""
    text = STANDARD_TEXT_MAP.get(chapter_name, "")
    return jsonify({"chapter": chapter_name, "text": text})


@app.route('/punctuate')
def punctuate_page():
    return render_template_string(HTML_PUNCTUATE)


# ── Helper functions ────────────────────────────────────────────────────────

def longest_common_substring_ratio(s1, s2):
    """Calculate similarity ratio based on longest common substring."""
    if not s1 or not s2:
        return 0.0

    m, n = len(s1), len(s2)
    # Use a simple sliding window approach
    max_len = 0
    # For efficiency with Chinese text, use character-level comparison
    for i in range(m):
        for j in range(n):
            k = 0
            while i + k < m and j + k < n and s1[i + k] == s2[j + k]:
                k += 1
            if k > max_len:
                max_len = k

    return max_len / max(len(s1), len(s2))


def rule_based_punctuation(text):
    """Apply basic punctuation rules for classical Chinese."""
    if not text:
        return text

    # Common function words that often end clauses
    result = text

    # Add commas after common particles
    result = re.sub(r'(者)([^也])', r'\1，\2', result)
    result = re.sub(r'(也)([^$])', r'\1。\2', result)

    # Question words followed by ？
    for qw in ['乎', '与', '邪', '何如', '何哉']:
        if qw in result:
            # Add ？after question words at sentence boundaries
            result = re.sub(rf'({qw})([^也矣焉耳乎与哉邪])', r'\1？\2', result)

    # 曰 followed by ：
    result = re.sub(r'曰(.)', r'曰："\1', result)

    # 矣 followed by 。
    result = re.sub(r'(矣)([^$])', r'\1。\2', result)

    # Clean up double punctuation
    result = re.sub(r'[。！？，；：]+', lambda m: m.group(0)[0], result)

    # Ensure it ends with a period
    if result and result[-1] not in '。！？':
        result += '。'

    return result


# ── HTML Templates ──────────────────────────────────────────────────────────

HTML_INDEX = '''<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>论语 — 智能阅读</title>
<style>
  * { margin: 0; padding: 0; box-sizing: border-box; }
  body {
    font-family: -apple-system, BlinkMacSystemFont, "SF Pro Display", "PingFang SC", "Noto Sans SC", "Microsoft YaHei", sans-serif;
    background: #f5f5f7;
    color: #1d1d1f;
    -webkit-font-smoothing: antialiased;
    line-height: 1.6;
  }

  .container { max-width: 800px; margin: 0 auto; padding: 24px 20px 60px; }

  /* Header */
  header {
    text-align: center;
    padding: 48px 0 40px;
  }
  header h1 {
    font-size: 40px;
    font-weight: 300;
    letter-spacing: 0.04em;
    color: #1d1d1f;
    margin-bottom: 8px;
  }
  header .subtitle {
    font-size: 16px;
    color: #86868b;
    font-weight: 400;
  }

  /* Search */
  .search-wrap {
    position: relative;
    margin-bottom: 36px;
  }
  .search-wrap input {
    width: 100%;
    height: 52px;
    border: none;
    border-radius: 12px;
    background: #fff;
    padding: 0 48px 0 20px;
    font-size: 17px;
    color: #1d1d1f;
    box-shadow: 0 1px 3px rgba(0,0,0,0.04);
    outline: none;
    transition: box-shadow 0.2s;
  }
  .search-wrap input:focus {
    box-shadow: 0 2px 12px rgba(0,0,0,0.08);
  }
  .search-wrap input::placeholder { color: #86868b; }
  .search-icon {
    position: absolute;
    right: 16px;
    top: 50%;
    transform: translateY(-50%);
    color: #86868b;
    font-size: 18px;
    pointer-events: none;
  }
  .search-results {
    display: none;
    background: #fff;
    border-radius: 16px;
    box-shadow: 0 4px 24px rgba(0,0,0,0.08);
    max-height: 480px;
    overflow-y: auto;
    margin-top: 8px;
    padding: 8px 0;
  }
  .search-results.active { display: block; }
  .search-result-item {
    padding: 14px 20px;
    cursor: pointer;
    border-bottom: 1px solid #f5f5f7;
    transition: background 0.15s;
  }
  .search-result-item:last-child { border-bottom: none; }
  .search-result-item:hover { background: #f5f5f7; }
  .search-result-item .verse-ref {
    font-size: 13px;
    color: #86868b;
    margin-bottom: 4px;
  }
  .search-result-item .verse-text {
    font-size: 16px;
    color: #1d1d1f;
    line-height: 1.5;
  }
  .search-empty {
    padding: 24px 20px;
    text-align: center;
    color: #86868b;
    font-size: 15px;
  }

  /* Tools bar */
  .tools-bar {
    display: flex;
    gap: 12px;
    margin-bottom: 36px;
    flex-wrap: wrap;
  }
  .tool-btn {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 10px 18px;
    border: none;
    border-radius: 12px;
    background: #fff;
    color: #1d1d1f;
    font-size: 15px;
    text-decoration: none;
    cursor: pointer;
    box-shadow: 0 1px 3px rgba(0,0,0,0.04);
    transition: box-shadow 0.2s;
  }
  .tool-btn:hover { box-shadow: 0 2px 12px rgba(0,0,0,0.08); }
  .tool-btn .icon { font-size: 18px; }

  /* Chapter list */
  .section-title {
    font-size: 13px;
    font-weight: 500;
    color: #86868b;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    margin-bottom: 16px;
    padding-left: 4px;
  }
  .chapter-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(180px, 1fr));
    gap: 10px;
  }
  .chapter-card {
    display: flex;
    align-items: center;
    gap: 12px;
    padding: 16px 18px;
    background: #fff;
    border-radius: 16px;
    text-decoration: none;
    color: #1d1d1f;
    box-shadow: 0 1px 3px rgba(0,0,0,0.04);
    transition: box-shadow 0.2s;
  }
  .chapter-card:hover { box-shadow: 0 2px 12px rgba(0,0,0,0.08); }
  .chapter-num {
    width: 36px;
    height: 36px;
    border-radius: 10px;
    background: #f5f5f7;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 14px;
    font-weight: 500;
    color: #86868b;
    flex-shrink: 0;
  }
  .chapter-info h3 {
    font-size: 16px;
    font-weight: 400;
    color: #1d1d1f;
  }
  .chapter-info span {
    font-size: 12px;
    color: #86868b;
  }

  /* Footer */
  footer {
    text-align: center;
    padding: 48px 0 24px;
    color: #86868b;
    font-size: 13px;
  }
  footer a { color: #86868b; text-decoration: underline; }

  /* Verse detail modal */
  .modal-overlay {
    display: none;
    position: fixed;
    inset: 0;
    background: rgba(0,0,0,0.3);
    z-index: 1000;
    align-items: center;
    justify-content: center;
    backdrop-filter: blur(8px);
    -webkit-backdrop-filter: blur(8px);
  }
  .modal-overlay.active { display: flex; }
  .modal-card {
    background: #fff;
    border-radius: 20px;
    width: 90%;
    max-width: 640px;
    max-height: 80vh;
    overflow-y: auto;
    box-shadow: 0 20px 60px rgba(0,0,0,0.15);
    padding: 32px;
  }
  .modal-close {
    float: right;
    width: 32px;
    height: 32px;
    border-radius: 16px;
    border: none;
    background: #f5f5f7;
    color: #86868b;
    font-size: 16px;
    cursor: pointer;
    display: flex;
    align-items: center;
    justify-content: center;
  }
  .modal-close:hover { background: #e8e8ed; }
  .modal-verse-id {
    font-size: 13px;
    color: #86868b;
    margin-bottom: 12px;
  }
  .modal-original {
    font-size: 20px;
    color: #1d1d1f;
    line-height: 1.7;
    margin-bottom: 24px;
    padding: 20px;
    background: #f5f5f7;
    border-radius: 12px;
  }
  .modal-section-label {
    font-size: 12px;
    font-weight: 500;
    color: #86868b;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    margin-bottom: 8px;
  }
  .modal-translation {
    font-size: 16px;
    color: #1d1d1f;
    line-height: 1.7;
    margin-bottom: 24px;
  }
  .annotation-item {
    padding: 10px 0;
    border-bottom: 1px solid #f5f5f7;
    font-size: 14px;
    line-height: 1.6;
  }
  .annotation-item:last-child { border-bottom: none; }
  .annotation-marker {
    display: inline-block;
    font-size: 12px;
    color: #86868b;
    margin-right: 6px;
    min-width: 18px;
  }

  /* Responsive */
  @media (max-width: 600px) {
    header h1 { font-size: 32px; }
    header { padding: 32px 0 28px; }
    .chapter-grid { grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); }
    .modal-card { padding: 20px; width: 95%; }
  }
</style>
</head>
<body>
<div class="container">

  <header>
    <h1>论语</h1>
    <p class="subtitle">杨伯峻《论语译注》 · 中华书局</p>
  </header>

  <!-- Search -->
  <div class="search-wrap">
    <input type="text" id="searchInput"
           placeholder="搜索原文、译文、注释…"
           autocomplete="off">
    <span class="search-icon">&#x1F50D;</span>
    <div class="search-results" id="searchResults"></div>
  </div>

  <!-- Tools -->
  <div class="tools-bar">
    <a href="/punctuate" class="tool-btn">
      <span class="icon">&#x270F;</span> 自动标点断句
    </a>
  </div>

  <!-- Chapters -->
  <div class="section-title">二十篇</div>
  <div class="chapter-grid">
    {% for ch in chapters %}
    <a href="/chapter/{{ ch.id }}" class="chapter-card">
      <div class="chapter-num">{{ ch.id }}</div>
      <div class="chapter-info">
        <h3>{{ ch.name }}</h3>
        <span>{{ ch.verse_count }} 章</span>
      </div>
    </a>
    {% endfor %}
  </div>

  <footer>
    数据来源：杨伯峻《论语译注》中华书局1980年版<br>
    <a href="https://github.com" target="_blank">开源代码</a>
  </footer>

</div>

<!-- Verse Modal -->
<div class="modal-overlay" id="verseModal">
  <div class="modal-card" id="verseModalContent"></div>
</div>

<script>
// ── Search ──────────────────────────────────────────────────────────────
const searchInput = document.getElementById('searchInput');
const searchResults = document.getElementById('searchResults');
let searchTimer = null;

searchInput.addEventListener('input', function() {
  clearTimeout(searchTimer);
  const q = this.value.trim();
  if (!q) {
    searchResults.classList.remove('active');
    return;
  }
  searchTimer = setTimeout(() => doSearch(q), 200);
});

searchInput.addEventListener('focus', function() {
  if (this.value.trim() && searchResults.children.length > 0) {
    searchResults.classList.add('active');
  }
});

document.addEventListener('click', function(e) {
  if (!e.target.closest('.search-wrap')) {
    searchResults.classList.remove('active');
  }
});

function doSearch(q) {
  fetch('/api/search?q=' + encodeURIComponent(q))
    .then(r => r.json())
    .then(data => {
      searchResults.innerHTML = '';
      if (data.results.length === 0) {
        searchResults.innerHTML = '<div class="search-empty">未找到相关结果</div>';
      } else {
        data.results.forEach(r => {
          const div = document.createElement('div');
          div.className = 'search-result-item';
          div.innerHTML = `
            <div class="verse-ref">${r.chapter_title} · ${r.verse_id}</div>
            <div class="verse-text">${escapeHtml(r.original)}</div>
          `;
          div.addEventListener('click', () => showVerseModal(r.verse_id));
          searchResults.appendChild(div);
        });
      }
      searchResults.classList.add('active');
    });
}

// ── Verse Modal ─────────────────────────────────────────────────────────
function showVerseModal(verseId) {
  searchResults.classList.remove('active');
  fetch('/api/verse/' + verseId)
    .then(r => r.json())
    .then(v => {
      let annosHtml = '';
      if (v.annotations && v.annotations.length > 0) {
        annosHtml = '<div class="modal-section-label">注释</div>';
        v.annotations.forEach(a => {
          annosHtml += `<div class="annotation-item"><span class="annotation-marker">${a.marker}</span>${escapeHtml(a.text)}</div>`;
        });
      }
      document.getElementById('verseModalContent').innerHTML = `
        <button class="modal-close" onclick="closeVerseModal()">&times;</button>
        <div class="modal-verse-id">${v.chapter_title} · ${v.id}</div>
        <div class="modal-original">${escapeHtml(v.original_clean)}</div>
        <div class="modal-section-label">译文</div>
        <div class="modal-translation">${escapeHtml(v.translation)}</div>
        ${annosHtml}
      `;
      document.getElementById('verseModal').classList.add('active');
    });
}

function closeVerseModal() {
  document.getElementById('verseModal').classList.remove('active');
}

document.getElementById('verseModal').addEventListener('click', function(e) {
  if (e.target === this) closeVerseModal();
});

document.addEventListener('keydown', function(e) {
  if (e.key === 'Escape') closeVerseModal();
});

function escapeHtml(text) {
  const div = document.createElement('div');
  div.textContent = text;
  return div.innerHTML;
}
</script>
</body>
</html>'''


HTML_CHAPTER = '''<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{{ chapter.title_full }} — 论语</title>
<style>
  * { margin: 0; padding: 0; box-sizing: border-box; }
  body {
    font-family: -apple-system, BlinkMacSystemFont, "SF Pro Display", "PingFang SC", "Noto Sans SC", "Microsoft YaHei", sans-serif;
    background: #f5f5f7;
    color: #1d1d1f;
    -webkit-font-smoothing: antialiased;
    line-height: 1.6;
  }

  .container { max-width: 720px; margin: 0 auto; padding: 20px 20px 60px; }

  /* Nav */
  .nav-bar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 12px 0 24px;
  }
  .nav-back {
    color: #1d1d1f;
    text-decoration: none;
    font-size: 15px;
    display: flex;
    align-items: center;
    gap: 4px;
  }
  .nav-back:hover { color: #86868b; }
  .nav-arrows {
    display: flex;
    gap: 8px;
  }
  .nav-arrow {
    padding: 8px 16px;
    border-radius: 10px;
    background: #fff;
    color: #1d1d1f;
    text-decoration: none;
    font-size: 14px;
    box-shadow: 0 1px 3px rgba(0,0,0,0.04);
    transition: box-shadow 0.2s;
  }
  .nav-arrow:hover { box-shadow: 0 2px 12px rgba(0,0,0,0.08); }
  .nav-arrow.disabled {
    color: #ccc;
    pointer-events: none;
    box-shadow: none;
  }

  /* Chapter header */
  .chapter-header {
    text-align: center;
    padding: 32px 0 36px;
  }
  .chapter-header h1 {
    font-size: 32px;
    font-weight: 300;
    letter-spacing: 0.04em;
    color: #1d1d1f;
    margin-bottom: 6px;
  }
  .chapter-header .verse-count {
    font-size: 14px;
    color: #86868b;
  }

  /* Verse cards */
  .verse-card {
    background: #fff;
    border-radius: 16px;
    padding: 22px 24px;
    margin-bottom: 10px;
    cursor: pointer;
    box-shadow: 0 1px 3px rgba(0,0,0,0.04);
    transition: box-shadow 0.2s;
    display: flex;
    gap: 16px;
    align-items: flex-start;
  }
  .verse-card:hover { box-shadow: 0 2px 12px rgba(0,0,0,0.08); }
  .verse-num {
    font-size: 12px;
    color: #86868b;
    font-weight: 500;
    min-width: 28px;
    padding-top: 2px;
    flex-shrink: 0;
  }
  .verse-text {
    font-size: 17px;
    color: #1d1d1f;
    line-height: 1.75;
    flex: 1;
  }

  /* Copy button */
  .copy-btn {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 6px 14px;
    border: none;
    border-radius: 8px;
    background: #f5f5f7;
    color: #86868b;
    font-size: 13px;
    cursor: pointer;
    margin-top: 8px;
    transition: background 0.2s;
  }
  .copy-btn:hover { background: #e8e8ed; }
  .copy-btn.copied { color: #34c759; }

  /* Footer */
  footer {
    text-align: center;
    padding: 48px 0 24px;
    color: #86868b;
    font-size: 13px;
  }

  /* Modal */
  .modal-overlay {
    display: none;
    position: fixed;
    inset: 0;
    background: rgba(0,0,0,0.3);
    z-index: 1000;
    align-items: center;
    justify-content: center;
    backdrop-filter: blur(8px);
    -webkit-backdrop-filter: blur(8px);
  }
  .modal-overlay.active { display: flex; }
  .modal-card {
    background: #fff;
    border-radius: 20px;
    width: 90%;
    max-width: 640px;
    max-height: 80vh;
    overflow-y: auto;
    box-shadow: 0 20px 60px rgba(0,0,0,0.15);
    padding: 32px;
  }
  .modal-close {
    float: right;
    width: 32px;
    height: 32px;
    border-radius: 16px;
    border: none;
    background: #f5f5f7;
    color: #86868b;
    font-size: 16px;
    cursor: pointer;
    display: flex;
    align-items: center;
    justify-content: center;
  }
  .modal-close:hover { background: #e8e8ed; }
  .modal-verse-id {
    font-size: 13px;
    color: #86868b;
    margin-bottom: 12px;
  }
  .modal-original {
    font-size: 20px;
    color: #1d1d1f;
    line-height: 1.7;
    margin-bottom: 24px;
    padding: 20px;
    background: #f5f5f7;
    border-radius: 12px;
  }
  .modal-section-label {
    font-size: 12px;
    font-weight: 500;
    color: #86868b;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    margin-bottom: 8px;
  }
  .modal-translation {
    font-size: 16px;
    color: #1d1d1f;
    line-height: 1.7;
    margin-bottom: 24px;
  }
  .annotation-item {
    padding: 10px 0;
    border-bottom: 1px solid #f5f5f7;
    font-size: 14px;
    line-height: 1.6;
  }
  .annotation-item:last-child { border-bottom: none; }
  .annotation-marker {
    display: inline-block;
    font-size: 12px;
    color: #86868b;
    margin-right: 6px;
    min-width: 18px;
  }

  @media (max-width: 600px) {
    .chapter-header h1 { font-size: 26px; }
    .verse-card { padding: 16px 18px; }
    .verse-text { font-size: 16px; }
    .modal-card { padding: 20px; width: 95%; }
  }
</style>
</head>
<body>
<div class="container">

  <div class="nav-bar">
    <a href="/" class="nav-back">&#8592; 目录</a>
    <div class="nav-arrows">
      {% if prev_id %}
      <a href="/chapter/{{ prev_id }}" class="nav-arrow">&#8592; 上一篇</a>
      {% else %}
      <span class="nav-arrow disabled">&#8592; 上一篇</span>
      {% endif %}
      {% if next_id %}
      <a href="/chapter/{{ next_id }}" class="nav-arrow">下一篇 &#8594;</a>
      {% else %}
      <span class="nav-arrow disabled">下一篇 &#8594;</span>
      {% endif %}
    </div>
  </div>

  <div class="chapter-header">
    <h1>{{ chapter.title_full }}</h1>
    <p class="verse-count">共 {{ chapter.verses|length }} 章</p>
  </div>

  <div id="verseList">
    {% for verse in chapter.verses %}
    <div class="verse-card" data-verse-id="{{ verse.id }}" onclick="showVerseModal('{{ verse.id }}')">
      <div class="verse-num">{{ verse.id }}</div>
      <div class="verse-text">
        {{ verse.original_clean }}
        <br>
        <button class="copy-btn" onclick="copyVerse(event, '{{ verse.id }}')">
          &#x1F4CB; 复制
        </button>
      </div>
    </div>
    {% endfor %}
  </div>

  <footer>
    <p>{{ chapter.title_full }} · 杨伯峻《论语译注》</p>
  </footer>

</div>

<!-- Verse Modal -->
<div class="modal-overlay" id="verseModal">
  <div class="modal-card" id="verseModalContent"></div>
</div>

<script>
function showVerseModal(verseId) {
  fetch('/api/verse/' + verseId)
    .then(r => r.json())
    .then(v => {
      let annosHtml = '';
      if (v.annotations && v.annotations.length > 0) {
        annosHtml = '<div class="modal-section-label">注释</div>';
        v.annotations.forEach(a => {
          annosHtml += '<div class="annotation-item"><span class="annotation-marker">' + a.marker + '</span>' + escapeHtml(a.text) + '</div>';
        });
      }
      document.getElementById('verseModalContent').innerHTML =
        '<button class="modal-close" onclick="closeVerseModal()">&times;</button>' +
        '<div class="modal-verse-id">' + escapeHtml(v.chapter_title) + ' · ' + v.id + '</div>' +
        '<div class="modal-original">' + escapeHtml(v.original_clean) + '</div>' +
        '<div class="modal-section-label">译文</div>' +
        '<div class="modal-translation">' + escapeHtml(v.translation) + '</div>' +
        annosHtml;
      document.getElementById('verseModal').classList.add('active');
    });
}

function closeVerseModal() {
  document.getElementById('verseModal').classList.remove('active');
}

document.getElementById('verseModal').addEventListener('click', function(e) {
  if (e.target === this) closeVerseModal();
});

document.addEventListener('keydown', function(e) {
  if (e.key === 'Escape') closeVerseModal();
});

function copyVerse(event, verseId) {
  event.stopPropagation();
  fetch('/api/verse/' + verseId)
    .then(r => r.json())
    .then(v => {
      const text = v.original_clean;
      navigator.clipboard.writeText(text).then(() => {
        const btn = event.target.closest('.copy-btn');
        btn.innerHTML = '&#x2713; 已复制';
        btn.classList.add('copied');
        setTimeout(() => {
          btn.innerHTML = '&#x1F4CB; 复制';
          btn.classList.remove('copied');
        }, 1500);
      });
    });
}

function escapeHtml(text) {
  const div = document.createElement('div');
  div.textContent = text;
  return div.innerHTML;
}
</script>
</body>
</html>'''


HTML_PUNCTUATE = '''<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>自动标点断句 — 论语</title>
<style>
  * { margin: 0; padding: 0; box-sizing: border-box; }
  body {
    font-family: -apple-system, BlinkMacSystemFont, "SF Pro Display", "PingFang SC", "Noto Sans SC", "Microsoft YaHei", sans-serif;
    background: #f5f5f7;
    color: #1d1d1f;
    -webkit-font-smoothing: antialiased;
    line-height: 1.6;
  }

  .container { max-width: 720px; margin: 0 auto; padding: 20px 20px 60px; }

  .nav-bar {
    padding: 12px 0 32px;
  }
  .nav-back {
    color: #1d1d1f;
    text-decoration: none;
    font-size: 15px;
    display: flex;
    align-items: center;
    gap: 4px;
  }
  .nav-back:hover { color: #86868b; }

  .page-header {
    text-align: center;
    padding: 16px 0 32px;
  }
  .page-header h1 {
    font-size: 28px;
    font-weight: 300;
    letter-spacing: 0.04em;
    color: #1d1d1f;
    margin-bottom: 6px;
  }
  .page-header p {
    font-size: 15px;
    color: #86868b;
    line-height: 1.6;
  }

  .input-card {
    background: #fff;
    border-radius: 16px;
    padding: 24px;
    margin-bottom: 16px;
    box-shadow: 0 1px 3px rgba(0,0,0,0.04);
  }
  .input-card label {
    display: block;
    font-size: 13px;
    font-weight: 500;
    color: #86868b;
    margin-bottom: 10px;
    text-transform: uppercase;
    letter-spacing: 0.06em;
  }
  .input-card textarea {
    width: 100%;
    min-height: 140px;
    border: none;
    resize: vertical;
    font-size: 20px;
    color: #1d1d1f;
    line-height: 1.8;
    font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Noto Sans SC", "Microsoft YaHei", serif;
    outline: none;
  }
  .input-card textarea::placeholder { color: #ccc; font-size: 16px; }

  .btn-row {
    display: flex;
    gap: 10px;
    margin-bottom: 24px;
  }
  .btn-primary {
    flex: 1;
    height: 48px;
    border: none;
    border-radius: 12px;
    background: #1d1d1f;
    color: #fff;
    font-size: 16px;
    cursor: pointer;
    transition: opacity 0.2s;
  }
  .btn-primary:hover { opacity: 0.85; }
  .btn-primary:disabled { opacity: 0.4; cursor: not-allowed; }
  .btn-secondary {
    height: 48px;
    padding: 0 20px;
    border: none;
    border-radius: 12px;
    background: #fff;
    color: #1d1d1f;
    font-size: 15px;
    cursor: pointer;
    box-shadow: 0 1px 3px rgba(0,0,0,0.04);
  }
  .btn-secondary:hover { box-shadow: 0 2px 12px rgba(0,0,0,0.08); }

  .result-card {
    display: none;
    background: #fff;
    border-radius: 16px;
    padding: 24px;
    box-shadow: 0 1px 3px rgba(0,0,0,0.04);
  }
  .result-card.active { display: block; }
  .result-header {
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 16px;
  }
  .result-badge {
    font-size: 12px;
    font-weight: 500;
    padding: 4px 10px;
    border-radius: 6px;
    background: #f5f5f7;
    color: #86868b;
  }
  .result-badge.exact { background: #e8f5e9; color: #2e7d32; }
  .result-badge.partial { background: #fff3e0; color: #e65100; }
  .result-badge.rule_based { background: #f5f5f7; color: #86868b; }
  .result-text {
    font-size: 20px;
    color: #1d1d1f;
    line-height: 1.8;
    padding: 20px;
    background: #f5f5f7;
    border-radius: 12px;
    word-break: break-all;
  }
  .result-actions {
    display: flex;
    gap: 10px;
    margin-top: 16px;
  }

  /* Example cards */
  .examples-title {
    font-size: 13px;
    font-weight: 500;
    color: #86868b;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    margin: 32px 0 12px;
    padding-left: 4px;
  }
  .example-chip {
    display: inline-block;
    padding: 8px 14px;
    margin: 4px;
    background: #fff;
    border-radius: 10px;
    font-size: 14px;
    color: #1d1d1f;
    cursor: pointer;
    box-shadow: 0 1px 3px rgba(0,0,0,0.04);
    transition: box-shadow 0.2s;
    border: none;
  }
  .example-chip:hover { box-shadow: 0 2px 12px rgba(0,0,0,0.08); }

  @media (max-width: 600px) {
    .input-card textarea { font-size: 18px; min-height: 100px; }
    .result-text { font-size: 18px; }
  }
</style>
</head>
<body>
<div class="container">

  <div class="nav-bar">
    <a href="/" class="nav-back">&#8592; 回到目录</a>
  </div>

  <div class="page-header">
    <h1>自动标点断句</h1>
    <p>输入《论语》无标点原文，一键添加标点符号<br>基于杨伯峻《论语译注》标点体系</p>
  </div>

  <div class="input-card">
    <label>输入无标点原文</label>
    <textarea id="inputText"
              placeholder="在此粘贴无标点的《论语》原文…&#10;例如：子曰学而时习之不亦说乎"></textarea>
  </div>

  <div class="btn-row">
    <button class="btn-primary" id="punctuateBtn" onclick="doPunctuate()">
      添加标点
    </button>
    <button class="btn-secondary" onclick="clearAll()">清空</button>
  </div>

  <div class="result-card" id="resultCard">
    <div class="result-header">
      <span class="result-badge" id="resultBadge">匹配结果</span>
      <button class="btn-secondary" onclick="copyResult()" style="font-size:13px;padding:6px 12px;">
        &#x1F4CB; 复制
      </button>
    </div>
    <div class="result-text" id="resultText"></div>
  </div>

  <div class="examples-title">试试这些例子</div>
  <div id="examples">
    <button class="example-chip" onclick="loadExample('example1')">
      子曰学而时习之不亦说乎有朋自远方来不亦乐乎
    </button>
    <button class="example-chip" onclick="loadExample('example2')">
      子曰为政以德譬如北辰居其所而众星共之
    </button>
    <button class="example-chip" onclick="loadExample('example3')">
      子曰温故而知新可以为师矣
    </button>
    <button class="example-chip" onclick="loadExample('example4')">
      子曰学而不思则罔思而不学则殆
    </button>
    <button class="example-chip" onclick="loadExample('example5')">
      子曰朝闻道夕死可矣
    </button>
  </div>

</div>

<script>
const examples = {
  example1: '子曰学而时习之不亦说乎有朋自远方来不亦乐乎人不知而不愠不亦君子乎',
  example2: '子曰为政以德譬如北辰居其所而众星共之',
  example3: '子曰温故而知新可以为师矣',
  example4: '子曰学而不思则罔思而不学则殆',
  example5: '子曰朝闻道夕死可矣'
};

function loadExample(key) {
  document.getElementById('inputText').value = examples[key];
  document.getElementById('resultCard').classList.remove('active');
}

function doPunctuate() {
  const text = document.getElementById('inputText').value.trim();
  if (!text) return;

  const btn = document.getElementById('punctuateBtn');
  btn.disabled = true;
  btn.textContent = '处理中…';

  fetch('/api/punctuate', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ text: text })
  })
    .then(r => r.json())
    .then(data => {
      const card = document.getElementById('resultCard');
      card.classList.add('active');
      document.getElementById('resultText').textContent = data.result;

      const badge = document.getElementById('resultBadge');
      badge.textContent = data.confidence === 'exact' ? '精确匹配' :
                          data.confidence === 'partial' ? '部分匹配 (' + data.score + '%)' :
                          '规则断句';
      badge.className = 'result-badge ' + data.confidence;

      btn.disabled = false;
      btn.textContent = '添加标点';
    })
    .catch(() => {
      btn.disabled = false;
      btn.textContent = '添加标点';
    });
}

function clearAll() {
  document.getElementById('inputText').value = '';
  document.getElementById('resultCard').classList.remove('active');
}

function copyResult() {
  const text = document.getElementById('resultText').textContent;
  navigator.clipboard.writeText(text).then(() => {
    // brief feedback
  });
}

// Allow Enter to submit (Ctrl+Enter)
document.getElementById('inputText').addEventListener('keydown', function(e) {
  if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
    doPunctuate();
  }
});
</script>
</body>
</html>'''


# ── Main ────────────────────────────────────────────────────────────────────

if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description='《论语》智能阅读网站')
    parser.add_argument('--host', default='0.0.0.0', help='Host to bind')
    parser.add_argument('--port', type=int, default=5000, help='Port to bind')
    parser.add_argument('--debug', action='store_true', help='Debug mode')
    args = parser.parse_args()

    print("\n" + "=" * 50)
    print("  《论语》智能阅读网站")
    print("  杨伯峻《论语译注》")
    print("=" * 50)
    print(f"\n  本地访问: http://localhost:{args.port}")
    print(f"  局域网访问: http://<your-ip>:{args.port}")
    print(f"\n  已加载 {len(CHAPTERS)} 篇, {sum(len(c['verses']) for c in CHAPTERS)} 章")
    print("\n" + "=" * 50 + "\n")

    app.run(host=args.host, port=args.port, debug=args.debug)
