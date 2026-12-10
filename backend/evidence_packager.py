"""
===============================================================================
EXAMPROCTOR v6.0 CLOUD EDITION — DUAL-LAYER EVIDENCE PACKAGER
===============================================================================
Packages candidate drafts into a tamper-proof cryptographic container.
Implements the v6.0 Dual-Layer Specification:
  - Layer 1: Human-readable syntax-colored source code preview
  - Layer 2: Base64-encoded In-Memory ZIP Archive preserving directory tree
  - Layer 3: Security telemetry and session audit JSON metadata
  - Layer 4: Cryptographic HMAC-SHA256 signature
Fully compatible with Faculty verify_evidence.py and batch_verify.py.
===============================================================================
"""

import os
import io
import re
import stat
import json
import hmac
import uuid
import base64
import hashlib
import zipfile
from datetime import datetime, timezone
from typing import Dict, Any, Tuple, Optional, List

from config import HMAC_SECRET_KEY

EXCLUDED_EXTENSIONS = {
    ".exe",
    ".class",
    ".o",
    ".obj",
    ".bin",
    ".pyc",
    ".dll",
    ".so",
    ".dylib",
    ".pyd",
    ".wasm",
}

BINARY_EXTENSIONS = {
    ".pdf",
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".ico",
    ".webp",
    ".bmp",
    ".zip",
    ".tar",
    ".gz",
    ".7z",
    ".rar",
    ".exe",
    ".bin",
    ".iso",
    ".dll",
    ".so",
    ".dylib",
    ".class",
    ".pyc",
    ".o",
    ".obj",
    ".wasm",
}


def detect_language(path: str) -> str:
    """Return human-readable programming language from file path."""
    ext = os.path.splitext(path)[1].lower()
    mapping = {
        ".py": "Python",
        ".cpp": "C++",
        ".cc": "C++",
        ".cxx": "C++",
        ".hpp": "C++ Header",
        ".c": "C",
        ".h": "C/C++ Header",
        ".java": "Java",
        ".js": "JavaScript",
        ".mjs": "JavaScript",
        ".cjs": "JavaScript",
        ".jsx": "React (JSX)",
        ".ts": "TypeScript",
        ".tsx": "React (TSX)",
        ".go": "Go",
        ".rs": "Rust",
        ".php": "PHP",
        ".rb": "Ruby",
        ".r": "R",
        ".R": "R",
        ".sh": "Bash/Shell",
        ".bash": "Bash/Shell",
        ".txt": "Text",
        ".md": "Markdown",
        ".json": "JSON",
        ".html": "HTML",
        ".htm": "HTML",
        ".css": "CSS",
        ".sql": "SQL",
    }
    return mapping.get(ext, "Generic Source")


def package_draft_files(
    draft_files: List[Dict[str, Any]],
    student_info: Dict[str, Any],
    secret_key: bytes = HMAC_SECRET_KEY,
) -> Dict[str, Any]:
    """
    Build dual-layer evidence container directly from candidate drafts.
    Returns dictionary with raw_container, hmac_signature, b64_zip, metadata, and preview.
    """
    key_bytes = (
        secret_key.encode("utf-8") if isinstance(secret_key, str) else secret_key
    )
    deduped_entries: Dict[str, bytes] = {}

    # 1. Filter and prepare entries (deduplicating rel_path, latest wins)
    for item in draft_files:
        if not isinstance(item, dict) or item.get("is_directory"):
            continue
        raw_path = (
            str(item.get("file_path") or "").replace("\\", "/").strip().lstrip("/")
        )
        if not raw_path or ".." in raw_path.split("/") or ":" in raw_path:
            continue
        rel_path = raw_path
        ext = os.path.splitext(rel_path)[1].lower()
        if (
            ext in EXCLUDED_EXTENSIONS
            or rel_path.startswith(".")
            or os.path.basename(rel_path).startswith("final_exam_")
        ):
            continue

        raw_content = item.get("file_content", "")
        if isinstance(raw_content, str):
            if raw_content.startswith("data:") and ";base64," in raw_content:
                try:
                    content_bytes = base64.b64decode(
                        raw_content.split(";base64,", 1)[1]
                    )
                except Exception:
                    content_bytes = raw_content.encode("utf-8")
            elif raw_content.startswith("__BASE64__:"):
                try:
                    content_bytes = base64.b64decode(raw_content[len("__BASE64__:") :])
                except Exception:
                    content_bytes = raw_content.encode("utf-8")
            else:
                content_bytes = raw_content.encode("utf-8")
        elif isinstance(raw_content, (bytes, bytearray)):
            content_bytes = bytes(raw_content)
        elif raw_content is None:
            content_bytes = b""
        else:
            content_bytes = str(raw_content).encode("utf-8")
        deduped_entries[rel_path] = content_bytes

    # Sort files deterministically
    file_entries: List[Tuple[str, bytes]] = sorted(
        deduped_entries.items(), key=lambda x: x[0]
    )
    total_files = len(file_entries)

    # 2. Build Layer 2: In-Memory ZIP Buffer
    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for rel_path, data in file_entries:
            zf.writestr(rel_path, data)

    zip_bytes = zip_buffer.getvalue()
    zip_b64 = base64.b64encode(zip_bytes).decode("ascii")

    # 3. Build Layer 1: Human-Readable Source Sections
    layer1_lines = []
    for idx, (rel_path, data) in enumerate(file_entries, 1):
        lang = detect_language(rel_path)
        size_bytes = len(data)
        ext = os.path.splitext(rel_path)[1].lower()
        layer1_lines.append(
            "# ============================================================================="
        )
        layer1_lines.append(
            f"# FILE {idx}/{total_files}: {rel_path} (Language: {lang}, Size: {size_bytes} bytes)"
        )
        layer1_lines.append(
            "# ============================================================================="
        )
        # Binary files must NEVER have raw binary or null bytes emitted into Layer 1 preview
        is_binary = (b"\x00" in data) or (ext in BINARY_EXTENSIONS)
        if is_binary:
            text_content = f"# [Binary file preserved in Layer 2 ZIP archive; omitted from preview: {rel_path} ({size_bytes} bytes)]"
        else:
            try:
                text_content = data.decode("utf-8", errors="replace").replace(
                    "\x00", ""
                )
            except Exception:
                text_content = (
                    f"# [Binary data omitted from preview: {size_bytes} bytes]"
                )
        # Sanitize layer 1 to prevent injection of evidence container boundary markers
        text_content = text_content.replace('"""', r"\"\"\"").replace("\x00", "")
        text_content = re.sub(
            r"WORKSPACE_ARCHIVE_B64\s*=",
            "WORKSPACE_ARCHIVE_B64_PREVIEW =",
            text_content,
        )
        text_content = re.sub(
            r"METADATA_JSON\s*=", "METADATA_JSON_PREVIEW =", text_content
        )
        text_content = re.sub(
            r"#\s*INTEGRITY_BLOCK_", "# INTEGRITY_PREVIEW_", text_content
        )
        text_content = re.sub(
            r"HMAC_SIGNATURE\s*=", "HMAC_SIGNATURE_PREVIEW =", text_content
        )
        layer1_lines.append(text_content)
        layer1_lines.append("")

    layer1_text = "\n".join(layer1_lines).replace("\x00", "")

    # 4. Build Layer 3: Audit Metadata
    timestamp_str = (
        student_info.get("timestamp") or datetime.now(timezone.utc).isoformat()
    )
    metadata = {
        "roll_number": str(student_info.get("roll_number", "UNKNOWN")).replace(
            "\x00", ""
        ),
        "student_name": str(student_info.get("student_name", "UNKNOWN")).replace(
            "\x00", ""
        ),
        "timestamp": timestamp_str,
        "total_files": total_files,
        "file_list": [rel for rel, _ in file_entries],
        "file_sha256": {
            rel: hashlib.sha256(data).hexdigest() for rel, data in file_entries
        },
        "violations": student_info.get("violations", []),
        "platform": "ExamProctor_v7",
    }
    for key in (
        "assigned_set",
        "exam_lab_id",
        "exam_title",
        "subject",
        "faculty_in_charge",
        "submit_mode",
        "timing",
        "violation_points",
        "login_count",
        "keystrokes",
    ):
        if key in student_info:
            val = student_info[key]
            metadata[key] = val.replace("\x00", "") if isinstance(val, str) else val

    def _strip_null(val: Any) -> Any:
        if isinstance(val, str):
            return val.replace("\x00", "")
        elif isinstance(val, dict):
            return {k: _strip_null(v) for k, v in val.items()}
        elif isinstance(val, list):
            return [_strip_null(v) for v in val]
        return val

    metadata = _strip_null(metadata)
    metadata_json = json.dumps(metadata, indent=2).replace("\x00", "")

    # 5. Build Signed Payload (Layers 1, 2, and 3)
    body = f'''# =============================================================================
# EXAM INTEGRITY EVIDENCE CONTAINER — POLYGLOT DUAL-LAYER SPECIFICATION v1.0
# =============================================================================
# ROLL NUMBER : {metadata["roll_number"]}
# CANDIDATE   : {metadata["student_name"]}
# TIMESTAMP   : {metadata["timestamp"]}
# TOTAL FILES : {total_files}
# EXAM LAB ID : {metadata.get("exam_lab_id", "")}
# PAPER SET   : {metadata.get("assigned_set", "")}
# =============================================================================

# --- LAYER 1: HUMAN-READABLE SOURCE SECTIONS ---
{layer1_text}

# --- LAYER 2: IN-MEMORY ZIP MANIFEST ---
WORKSPACE_ARCHIVE_B64 = """
{zip_b64}
"""

# --- LAYER 3: AUDIT METADATA ---
METADATA_JSON = """
{metadata_json}
"""
'''
    body = (
        body.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "").rstrip("\n")
    )
    marker_uuid = str(uuid.uuid4())
    signature = hmac.new(key_bytes, body.encode("utf-8"), hashlib.sha256).hexdigest()

    container = (body + f"""
# INTEGRITY_BLOCK_{marker_uuid}_START
# =============================================================================
# INTEGRITY VERIFICATION (HMAC-SHA256)
# Any modification to this file will invalidate the signature.
# SIGNATURE: {signature}
# MARKER: {marker_uuid}
# =============================================================================
HMAC_SIGNATURE = "{signature}"
""").replace("\x00", "")

    # Fast self-check: verify container structure, metadata JSON, and HMAC signature
    # without redundant full ZIP base64 decoding & decompression during batch sealing.
    is_valid, _, count = verify_and_unpack(
        container, secret_key=key_bytes, verify_archive=False
    )
    if not is_valid or count != total_files:
        raise ValueError(
            "[CRITICAL] Internal verification of packaged evidence failed!"
        )

    return {
        "roll_number": metadata["roll_number"],
        "student_name": metadata["student_name"],
        "total_files": total_files,
        "layer1_preview": layer1_text,
        "layer2_zip_b64": zip_b64,
        "metadata_json": metadata,
        "hmac_signature": signature,
        "raw_container": container,
        "status": "VERIFIED",
    }


def verify_and_unpack(
    evidence_text: str,
    extract_dir: Optional[str] = None,
    secret_key: bytes = HMAC_SECRET_KEY,
    verify_archive: bool = True,
) -> Tuple[bool, Dict[str, Any], int]:
    """
    Verify HMAC signature of evidence container.
    If valid and extract_dir is provided, extracts workspace files safely (Zip Slip protected).
    """
    key_bytes = (
        secret_key.encode("utf-8") if isinstance(secret_key, str) else secret_key
    )
    marker_matches = list(
        re.finditer(r"\n# INTEGRITY_BLOCK_([a-zA-Z0-9_\-]+)_START", evidence_text)
    )
    if not marker_matches:
        marker_matches = list(
            re.finditer(r"# INTEGRITY_BLOCK_([a-zA-Z0-9_\-]+)_START", evidence_text)
        )

    if marker_matches:
        last_marker = marker_matches[-1]
        marker_uuid = last_marker.group(1)
        signed_region = evidence_text[: last_marker.start()]
        footer_region = evidence_text[last_marker.start() :].replace("\r\n", "\n").replace("\r", "\n")
        body_to_verify = (
            signed_region
            .replace("\r\n", "\n")
            .replace("\r", "\n")
            .rstrip("\n")
        )
        computed_sig = hmac.new(
            key_bytes, body_to_verify.encode("utf-8"), hashlib.sha256
        ).hexdigest()

        footer_re = re.compile(
            r"^\n?# INTEGRITY_BLOCK_" + re.escape(marker_uuid) + r"_START\n"
            r"(?:# =+\n"
            r"# INTEGRITY VERIFICATION \(HMAC-SHA256\)\n"
            r"# Any modification to this file will invalidate the signature\.\n"
            r"# SIGNATURE:\s*([a-f0-9]{64})\n"
            r"# MARKER:\s*" + re.escape(marker_uuid) + r"\n"
            r"# =+\n)?"
            r'HMAC_SIGNATURE\s*=\s*["\']([a-f0-9]{64})["\']\s*$'
        )
        fm = footer_re.match(footer_region)
        if not fm or (fm.group(1) and fm.group(1) != fm.group(2)):
            raise ValueError("[CRITICAL] TAMPERED: Invalid or trailing content in integrity footer!")
        extracted_sig = fm.group(2)
        search_scope = signed_region
    else:
        sig_matches = list(
            re.finditer(r'HMAC_SIGNATURE\s*=\s*["\']([a-f0-9]{64})["\']', evidence_text)
        )
        if not sig_matches:
            sig_matches = list(re.finditer(r"# SIGNATURE:\s*([a-f0-9]{64})", evidence_text))
        if not sig_matches:
            raise ValueError("Missing HMAC signature in evidence file")
        extracted_sig = sig_matches[-1].group(1)
        search_scope = evidence_text

    zip_matches = list(
        re.finditer(
            r'WORKSPACE_ARCHIVE_B64\s*=\s*"""(.*?)"""', search_scope, re.DOTALL
        )
    )
    if not zip_matches:
        raise ValueError("Missing WORKSPACE_ARCHIVE_B64 layer in evidence file")
    zip_b64 = zip_matches[-1].group(1).strip()

    meta_matches = list(
        re.finditer(r'METADATA_JSON\s*=\s*"""(.*?)"""', search_scope, re.DOTALL)
    )
    if not meta_matches:
        raise ValueError("Missing METADATA_JSON layer in evidence file")
    metadata_json = meta_matches[-1].group(1).strip()
    metadata = json.loads(metadata_json)

    if not marker_matches:
        # Fallback to alternate payload structure
        layer1_match = re.search(
            r"# --- LAYER 1: HUMAN-READABLE SOURCE SECTIONS ---\n(.*?)\n# --- LAYER 2: IN-MEMORY ZIP MANIFEST ---",
            evidence_text,
            re.DOTALL,
        )
        layer1_text = layer1_match.group(1).strip() if layer1_match else ""
        payload_to_verify = (
            f"{layer1_text}\n---LAYER2---\n{zip_b64}\n---LAYER3---\n{metadata_json}"
        )
        computed_sig = hmac.new(
            key_bytes, payload_to_verify.encode("utf-8"), hashlib.sha256
        ).hexdigest()

    if not hmac.compare_digest(computed_sig, extracted_sig):
        raise ValueError("[CRITICAL] TAMPERED: Cryptographic HMAC signature mismatch!")

    if not verify_archive and not extract_dir:
        return True, metadata, int(metadata.get("total_files") or 0)

    zip_bytes = base64.b64decode(zip_b64.encode("ascii"))
    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
        names = zf.namelist()
        file_count = len(names)
        expected_total = metadata.get("total_files")
        if expected_total is not None and int(expected_total) != file_count:
            raise ValueError("[CRITICAL] TAMPERED: Archive file count does not match signed metadata!")
        expected_files = metadata.get("file_list")
        if isinstance(expected_files, list) and sorted(names) != sorted(expected_files):
            raise ValueError("[CRITICAL] TAMPERED: Archive file list does not match signed metadata!")
        expected_hashes = metadata.get("file_sha256")
        if isinstance(expected_hashes, dict):
            for name in names:
                exp_hash = expected_hashes.get(name)
                if exp_hash is not None:
                    actual_hash = hashlib.sha256(zf.read(name)).hexdigest()
                    if not hmac.compare_digest(actual_hash, str(exp_hash)):
                        raise ValueError(f"[CRITICAL] TAMPERED: File checksum mismatch for {name}!")
        if extract_dir:
            os.makedirs(extract_dir, exist_ok=True)
            resolved_target = os.path.realpath(os.path.abspath(extract_dir))
            for member in zf.infolist():
                if stat.S_ISLNK(member.external_attr >> 16):
                    raise PermissionError(
                        f"[SECURITY ALERT] Symlink detected in evidence archive: {member.filename}"
                    )
                dest_path = os.path.realpath(
                    os.path.abspath(os.path.join(resolved_target, member.filename))
                )
                try:
                    common = os.path.commonpath([dest_path, resolved_target])
                except ValueError as exc:
                    raise PermissionError(
                        f"[SECURITY ALERT] Zip Slip path traversal detected: {member.filename}"
                    ) from exc
                if common != resolved_target:
                    raise PermissionError(
                        f"[SECURITY ALERT] Zip Slip path traversal detected: {member.filename}"
                    )
            zf.extractall(resolved_target)

    return True, metadata, file_count
