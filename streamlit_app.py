import base64
import requests
import streamlit as st
import streamlit.components.v1 as components

# =========================================================
# CONFIG
# =========================================================
API_BASE = "http://localhost:8000"
DOCS_LIST_PATH = "/documents" 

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
                timeout=20,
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
    r = requests.get(f"{API_BASE}{DOCS_LIST_PATH}", timeout=10)
    r.raise_for_status()
    docs = r.json()
except Exception as e:
    st.error("API not reachable or returned an error. Make sure FastAPI is running.")
    st.stop()

if not docs:
    st.info("No documents uploaded yet.")
    st.stop()

labels = {f"{d.get('filename', 'file')} ({str(d.get('doc_id', ''))[:6]})": d.get('doc_id') for d in docs}
selected_label = st.selectbox("Select a document", list(labels.keys()))
selected_doc_id = labels[selected_label]

if st.button("Open Document"):
    st.session_state.active_doc_id = selected_doc_id

# =========================================================
# VIEWER (BASE64 EMBED)
# =========================================================
st.divider()
st.header("Document Viewer")

if not st.session_state.active_doc_id:
    st.info("Select a document and click Open Document to view it.")
    st.stop()

pdf_url = f"{API_BASE}/docs/{st.session_state.active_doc_id}/latest"

try:
    pdf_resp = requests.get(pdf_url, timeout=20)
    pdf_resp.raise_for_status()
except Exception as e:
    st.error("Failed to load PDF from API.")
    st.code(str(e))
    st.stop()

# Download button
st.download_button(
    "Download latest PDF",
    data=pdf_resp.content,
    file_name="latest.pdf",
    mime="application/pdf",
)

# Base64 embed with proper closing tags
pdf_b64 = base64.b64encode(pdf_resp.content).decode("utf-8")
iframe_html = f'<iframe src="data:application/pdf;base64,{pdf_b64}" width="100%" height="820" style="border:none;"></iframe>'

components.html(iframe_html, height=850)