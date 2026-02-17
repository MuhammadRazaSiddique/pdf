import re
from urllib.parse import quote

from fastapi import APIRouter, UploadFile, File, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy.orm import Session

from botocore.exceptions import ClientError

from ..db.session import get_db
from ..db.models import Document, Version
from ..services.storage import ensure_bucket, put_object, get_object_bytes

router = APIRouter()


def _content_disposition_inline(filename: str) -> str:
    """
    Build a Unicode-safe Content-Disposition header value.

    Starlette encodes headers as latin-1; a raw Unicode filename (e.g., em dash —)
    will crash with UnicodeEncodeError. So we provide:
      - filename="ASCII fallback"
      - filename*=UTF-8''<percent-encoded-unicode>
    """
    orig = filename or "latest.pdf"

    # ASCII fallback: remove non-ascii chars; if empty, use a default.
    ascii_fallback = orig.encode("ascii", "ignore").decode("ascii")
    if not ascii_fallback:
        ascii_fallback = "latest.pdf"

    # Sanitize fallback to avoid header injection / broken quotes
    ascii_fallback = re.sub(r'["\\\r\n]', "_", ascii_fallback)

    # RFC 5987 encoding for full unicode filename
    utf8_encoded = quote(orig, safe="")

    return f'inline; filename="{ascii_fallback}"; filename*=UTF-8\'\'{utf8_encoded}'


def _ensure_pdf(file: UploadFile, data: bytes) -> None:
    """Small helper to validate file input."""
    if file.content_type != "application/pdf":
        raise HTTPException(status_code=400, detail="Only PDF supported for now")
    if not data:
        raise HTTPException(status_code=400, detail="Empty file uploaded")


@router.post("/upload")
async def upload(file: UploadFile = File(...), db: Session = Depends(get_db)):
    """
    Upload PDF -> create Document + Version 1
    Storage key format: docs/{doc_id}/v1.pdf

    Safety:
    - If storage upload fails, rollback DB so we don't leave broken rows.
    """
    # Ensure bucket exists before any DB work
    try:
        ensure_bucket()
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Storage bucket setup failed: {e}")

    data = await file.read()
    _ensure_pdf(file, data)

    try:
        # 1) Create Document
        doc = Document(filename=file.filename, content_type=file.content_type)
        db.add(doc)
        db.flush()  # assigns doc.id

        # 2) Upload to MinIO/S3 first
        version_number = 1
        storage_key = f"docs/{doc.id}/v{version_number}.pdf"
        put_object(storage_key, data, content_type=file.content_type)

        # 3) Create Version row
        ver = Version(document_id=doc.id, version_number=version_number, storage_key=storage_key)
        db.add(ver)
        db.flush()  # assigns ver.id

        # 4) Set current_version_id
        doc.current_version_id = ver.id

        db.commit()
        return {"doc_id": doc.id, "version": version_number, "storage_key": storage_key}

    except Exception as e:
        db.rollback()
        # NOTE: If put_object succeeded but commit failed, you may have an orphan object.
        # For MVP/dev this is acceptable; later you can add delete_object(storage_key).
        raise HTTPException(status_code=500, detail=f"Upload failed: {e}")


@router.post("/docs/{doc_id}/upload")
async def upload_to_existing(doc_id: str, file: UploadFile = File(...), db: Session = Depends(get_db)):
    """
    Upload PDF -> create a NEW version for an existing document.

    - Finds the next version_number (max+1)
    - Uploads to storage key: docs/{doc_id}/v{next}.pdf
    - Creates Version row and updates documents.current_version_id

    This endpoint is the fix for cases where DB has versions but the object is missing in MinIO.
    """
    # Ensure bucket exists
    try:
        ensure_bucket()
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Storage bucket setup failed: {e}")

    data = await file.read()
    _ensure_pdf(file, data)

    # 1) Ensure document exists
    doc = db.query(Document).filter(Document.id == doc_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")

    try:
        # 2) Compute next version_number
        last = (
            db.query(Version)
            .filter(Version.document_id == doc_id)
            .order_by(Version.version_number.desc())
            .first()
        )
        next_version_number = 1 if not last else (last.version_number + 1)

        # 3) Upload to storage first
        storage_key = f"docs/{doc_id}/v{next_version_number}.pdf"
        put_object(storage_key, data, content_type=file.content_type)

        # 4) Create Version row
        ver = Version(document_id=doc_id, version_number=next_version_number, storage_key=storage_key)
        db.add(ver)
        db.flush()  # assigns ver.id

        # 5) Update current_version_id and (optional) filename/content_type
        doc.current_version_id = ver.id
        doc.filename = file.filename
        doc.content_type = file.content_type

        db.commit()
        return {"doc_id": doc_id, "version": next_version_number, "storage_key": storage_key}

    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"Upload to existing doc failed: {e}")


@router.get("/docs/{doc_id}/latest")
def latest(doc_id: str, db: Session = Depends(get_db)):
    """
    Download latest PDF version.

    Fixes:
    - If storage key is missing (NoSuchKey), return 404 instead of 500.
    - If get_object_bytes returns None/empty, return 404 instead of 500.
    - Prevent UnicodeEncodeError in Content-Disposition when filename has Unicode (e.g., —).
    """
    doc = db.query(Document).filter(Document.id == doc_id).first()
    if not doc or not doc.current_version_id:
        raise HTTPException(status_code=404, detail="Document not found")

    ver = db.query(Version).filter(Version.id == doc.current_version_id).first()
    if not ver or not ver.storage_key:
        raise HTTPException(status_code=404, detail="Latest version not found")

    try:
        pdf_bytes = get_object_bytes(ver.storage_key)

    except ClientError as e:
        # Handle MinIO/S3 missing object key gracefully
        code = (e.response or {}).get("Error", {}).get("Code", "")
        if code in ("NoSuchKey", "404", "NotFound"):
            raise HTTPException(
                status_code=404,
                detail=f"PDF object missing in storage for this document (key={ver.storage_key})",
            )
        raise HTTPException(status_code=500, detail=f"Storage read failed: {code}")

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Storage read failed: {e}")

    # If storage layer returns None/empty, return 404
    if not pdf_bytes:
        raise HTTPException(
            status_code=404,
            detail=f"PDF bytes missing/empty for this document (key={ver.storage_key})",
        )

    # Unicode-safe Content-Disposition (inline)
    cd = _content_disposition_inline(doc.filename or "latest.pdf")
    headers = {"Content-Disposition": cd}

    return Response(content=pdf_bytes, media_type="application/pdf", headers=headers)


@router.get("/docs/{doc_id}/versions")
def versions(doc_id: str, db: Session = Depends(get_db)):
    doc = db.query(Document).filter(Document.id == doc_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")

    vers = (
        db.query(Version)
        .filter(Version.document_id == doc_id)
        .order_by(Version.version_number.asc())
        .all()
    )

    return {
        "doc_id": doc_id,
        "current_version_id": doc.current_version_id,
        "versions": [
            {
                "version_id": v.id,
                "version_number": v.version_number,
                "storage_key": v.storage_key,
                "created_at": v.created_at.isoformat(),
            }
            for v in vers
        ],
    }


@router.get("/docs/{doc_id}")
def get_document(doc_id: str, db: Session = Depends(get_db)):
    """
    (Optional but useful) Fetch document metadata quickly.
    Helps debugging and UI details.
    """
    doc = db.query(Document).filter(Document.id == doc_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")

    return {
        "doc_id": doc.id,
        "filename": doc.filename,
        "content_type": doc.content_type,
        "created_at": doc.created_at.isoformat(),
        "current_version_id": doc.current_version_id,
    }


@router.get("/documents")
def list_documents(db: Session = Depends(get_db)):
    docs = db.query(Document).order_by(Document.created_at.desc()).all()

    return [
        {
            "doc_id": d.id,
            "filename": d.filename,
            "created_at": d.created_at.isoformat(),
            "current_version_id": d.current_version_id,
        }
        for d in docs
    ]