"""Private Cloudflare R2 object storage. No credentials or media are written to Git."""
from __future__ import annotations
import os
from pathlib import Path
import boto3

def _client():
    required=("R2_ENDPOINT_URL","R2_ACCESS_KEY_ID","R2_SECRET_ACCESS_KEY","R2_BUCKET")
    missing=[name for name in required if not os.environ.get(name)]
    if missing: raise RuntimeError("Private R2 is not configured; missing Actions secrets: "+", ".join(missing))
    return boto3.client("s3",endpoint_url=os.environ["R2_ENDPOINT_URL"],
        aws_access_key_id=os.environ["R2_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["R2_SECRET_ACCESS_KEY"],region_name="auto")

def put_private(local_path: str|Path,key: str)->None:
    # R2 encrypts objects at rest; avoid unsupported S3 SSE headers.
    _client().upload_file(str(local_path),os.environ["R2_BUCKET"],key)

def get_private(key: str,local_path: str|Path)->Path:
    target=Path(local_path);target.parent.mkdir(parents=True,exist_ok=True)
    _client().download_file(os.environ["R2_BUCKET"],key,str(target))
    if not target.is_file() or target.stat().st_size==0: raise RuntimeError("R2 object is empty: "+key)
    return target

def get_private_optional(key: str,local_path: str|Path)->Path|None:
    try: return get_private(key,local_path)
    except Exception as exc:
        if "404" in str(exc) or "NoSuchKey" in str(exc): return None
        raise

def rig_key(dress: str,filename: str)->str:
    safe="".join(c for c in str(dress) if c.isalnum() or c in "-_")
    if not safe or safe in {".",".."}: raise ValueError("Invalid outfit name")
    return f"reels-swapper/character/{safe}/{filename}"
