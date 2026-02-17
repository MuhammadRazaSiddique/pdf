import base64
import os
import requests
import streamlit as st
import streamlit.components.v1 as components

# =========================================================
# CONFIG
# =========================================================
API_BASE = os.getenv("API_BASE", "http://localhost:8000")
DOCS_LIST_PATH = "/documents"

# Recommended PDF.js legacy build (stable globals)
PDFJS_CDN = "https://cdn.jsdelivr.net/npm/pdfjs-dist@3.11.174/legacy/build/pdf.min.js"

# If you host pdfjs locally via FastAPI static, you can set this path:
PDFJS_LOCAL = f"{API_BASE}/static/pdfjs/pdf.min.js"


# =========================================================
# PDF VIEWERS
# =========================================================

def render_pdf_native_embed(pdf_bytes: bytes, *, height: int = 850):
    """
    Fallback: Use browser native PDF renderer via <embed>.
    Works in many environments; if browser blocks it, user still has download.
    """
    b64 = base64.b64encode(pdf_bytes).decode("utf-8")
    html = f"""
    <div style="border:1px solid #e5e7eb; border-radius:8px; overflow:hidden;">
      data:application/pdf;base64,{b64}
    </div>
    """
    components.html(html, height=height + 20, scrolling=True)


def render_pdf_with_pdfjs(pdf_bytes: bytes, *, height: int = 850):
    """
    Render PDF bytes using PDF.js inside a Streamlit component.

    Key improvements:
    - Uses legacy build to ensure window.pdfjsLib exists
    - Passes PDF bytes as {data: Uint8Array} (no Blob URL)
    - disableWorker: true (prevents sandbox worker issues)
    - visible error panel if anything fails
    """
    pdf_b64 = base64.b64encode(pdf_bytes).decode("utf-8")

    html = f"""
    <div style="font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif;">

      <div style="display:flex; gap:10px; align-items:center; margin-bottom:10px;">
        <button id="prevBtn">◀ Prev</button>
        <button id="nextBtn">Next ▶</button>
        <span>Page: <span id="page_num">1</span> / <span id="page_count">?</span></span>
        <span id="status" style="margin-left:auto; color:#6b7280;"></span>
      </div>

      <div id="err"
           style="display:none; padding:10px; border:1px solid #fecaca;
                  background:#fff1f2; color:#991b1b; border-radius:8px; margin-bottom:10px;">
      </div>

      <div id="canvasWrap" style="border:1px solid #e5e7eb; border-radius:8px; overflow:auto;">
        <canvas id="the-canvas" style="display:block; width:100%;"></canvas>
      </div>

      <div id="fallback"
           style="display:none; margin-top:12px; padding:10px; border:1px dashed #d1d5db;
                  border-radius:8px; color:#374151;">
        PDF.js failed to render. You can still download the PDF above.
      </div>

    </div>

    <script>
      const STATUS = document.getElementById('status');
      const ERR = document.getElementById('err');
      const FALLBACK = document.getElementById('fallback');

      const prevBtn = document.getElementById('prevBtn');
      const nextBtn = document.getElementById('nextBtn');

      function setStatus(msg) {{
        STATUS.textContent = msg || '';
      }}

      function showError(msg) {{
        ERR.style.display = 'block';
        ERR.textContent = msg;
        console.error(msg);
      }}

      function showFallback() {{
        FALLBACK.style.display = 'block';
      }}

      function loadScript(src) {{
        return new Promise((resolve, reject) => {{
          const s = document.createElement('script');
          s.src = src;
          s.async = true;
          s.onload = () => resolve(src);
          s.onerror = () => reject(new Error('Failed to load script: ' + src));
          document.head.appendChild(s);
        }});
      }}

      async function ensurePdfJs() {{
        // Try local first, then CDN
        try {{
          setStatus('Loading PDF.js (local)…');
          await loadScript('{PDFJS_LOCAL}');
          return;
        }} catch (e1) {{
          try {{
            setStatus('Loading PDF.js (CDN)…');
            await loadScript('{PDFJS_CDN}');
            return;
          }} catch (e2) {{
            throw new Error('PDF.js failed to load (local and CDN). ' + e2.message);
          }}
        }}
      }}

      function base64ToUint8Array(b64) {{
        const raw = atob(b64);
        const bytes = new Uint8Array(raw.length);
        for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
        return bytes;
      }}

      let pdfDoc = null;
      let pageNum = 1;
      let pageRendering = false;
      let pageNumPending = null;

      const canvas = document.getElementById('the-canvas');
      const ctx = canvas.getContext('2d');

      function computeScaleToFit(page) {{
        // Fit page to container width
        const wrap = document.getElementById('canvasWrap');
        const desiredWidth = Math.max(300, wrap.clientWidth - 20);
        const viewport1 = page.getViewport({{ scale: 1 }});
        return desiredWidth / viewport1.width;
      }}

      function renderPage(num) {{
        pageRendering = true;
        setStatus('Rendering page ' + num + '…');

        pdfDoc.getPage(num).then((page) => {{
          const scale = computeScaleToFit(page);
          const viewport = page.getViewport({{ scale }});

          canvas.height = viewport.height;
          canvas.width = viewport.width;

          const renderTask = page.render({{ canvasContext: ctx, viewport }});
          renderTask.promise.then(() => {{
            pageRendering = false;
            document.getElementById('page_num').textContent = pageNum;
            setStatus('');
            if (pageNumPending !== null) {{
              const pending = pageNumPending;
              pageNumPending = null;
              renderPage(pending);
            }}
          }});
        }}).catch((err) => {{
          showError('Render error: ' + (err?.message || err));
          setStatus('');
          showFallback();
        }});
      }}

      function queueRenderPage(num) {{
        if (pageRendering) {{
          pageNumPending = num;
        }} else {{
          renderPage(num);
        }}
      }}

      prevBtn.onclick = function() {{
        if (!pdfDoc || pageNum <= 1) return;
        pageNum--;
        queueRenderPage(pageNum);
      }};

      nextBtn.onclick = function() {{
        if (!pdfDoc || pageNum >= pdfDoc.numPages) return;
        pageNum++;
        queueRenderPage(pageNum);
      }};

      (async function init() {{
        try {{
          await ensurePdfJs();

          // Legacy build should expose window.pdfjsLib
          const pdfjsLib = window.pdfjsLib;
          if (!pdfjsLib) {{
            throw new Error('PDF.js loaded but window.pdfjsLib is not available. Use legacy build.');
          }}

          setStatus('Loading document…');
          const bytes = base64ToUint8Array('{pdf_b64}');

          // IMPORTANT: disableWorker avoids Streamlit iframe worker restrictions
          const loadingTask = pdfjsLib.getDocument({{
            data: bytes,
            disableWorker: true
          }});

          loadingTask.promise.then((pdf) => {{
            pdfDoc = pdf;
            document.getElementById('page_count').textContent = pdfDoc.numPages;
            renderPage(pageNum);

            // Re-render on resize to keep fit-to-width correct
            window.addEventListener('resize', () => {{
              if (pdfDoc) queueRenderPage(pageNum);
            }});
          }}).catch((err) => {{
            showError('PDF load error: ' + (err?.message || err));
            setStatus('');
            showFallback();
          }});

        }} catch (err) {{
          showError('Failed to initialize viewer: ' + (err?.message || err));
          setStatus('');
          showFallback();
        }}
      }})();
    </script>
    """

    components.html(html, height=height + 80, scrolling=True)


# =========================================================
# PAGE SETUP
# =========================================================
st.set_page_config(page_title="PDF AI Actions — MVP", layout="wide")
st.title("📄 PDF AI Actions — MVP")

# =========================================================
# SESSION STATE
# =========================================================
if "active_doc_id" not in st.session_state:
    st.session_state.active_doc_id = None

# =========================================================
# UPLOAD
# =========================================================
st.header("Upload PDF")
uploaded_file = st.file_uploader("Choose a PDF file", type=["pdf"])

if uploaded_file and st.button("Upload"):
    with st.spinner("Uploading..."):
        try:
            resp = requests.post(
                f"{API_BASE}/upload",
                files={"file": (uploaded_file.name, uploaded_file.getvalue(), "application/pdf")},
                timeout=60,
            )
            if resp.status_code == 200:
                st.success("Uploaded successfully")
                st.session_state.active_doc_id = None
                st.rerun()
            else:
                st.error(f"Upload failed ({resp.status_code})")
                st.code(resp.text)
        except requests.exceptions.RequestException as e:
            st.error("Upload failed — API not reachable.")
            st.code(str(e))

st.divider()

# =========================================================
# DOCUMENTS LIST
# =========================================================
st.header("Documents")

try:
    r = requests.get(f"{API_BASE}{DOCS_LIST_PATH}", timeout=30)
    r.raise_for_status()
    docs = r.json()
except Exception as e:
    st.error("API not reachable or returned an error. Make sure FastAPI is running.")
    st.code(str(e))
    st.stop()

if not docs:
    st.info("No documents uploaded yet.")
    st.stop()

labels = {
    f"{d.get('filename', 'file')} ({str(d.get('doc_id', ''))[:6]})": d.get("doc_id")
    for d in docs
}
selected_label = st.selectbox("Select a document", list(labels.keys()))
selected_doc_id = labels[selected_label]

if st.button("Open Document"):
    st.session_state.active_doc_id = selected_doc_id

# =========================================================
# VIEWER
# =========================================================
st.divider()
st.header("Document Viewer")

if not st.session_state.active_doc_id:
    st.info("Select a document and click Open Document to view it.")
    st.stop()

pdf_url = f"{API_BASE}/docs/{st.session_state.active_doc_id}/latest"

try:
    pdf_resp = requests.get(pdf_url, timeout=60)
    pdf_resp.raise_for_status()
except Exception as e:
    st.error("Failed to load PDF from API.")
    st.code(str(e))
    st.stop()

st.download_button(
    "Download latest PDF",
    data=pdf_resp.content,
    file_name="latest.pdf",
    mime="application/pdf",
)

# Try PDF.js first; if it fails you'll see an error box and fallback note.
render_pdf_with_pdfjs(pdf_resp.content, height=850)

# Optional always-on fallback (uncomment if you want both):
# st.subheader("Fallback viewer")
# render_pdf_native_embed(pdf_resp.content, height=850)