"""Shared by tests/test_customer_files*.py. The platform's real object store class (S3ArtifactStore) over an in-memory
S3 client (the one outside boundary), and small real files: PDFs written with pypdf, videos written with ffmpeg."""
import io
import subprocess
from pathlib import Path

from omni_prod.customer_files import video as V
from omni_prod.storage import S3ArtifactStore


class MemoryS3:
    def __init__(self):
        self.objects: dict[str, tuple[bytes, dict]] = {}

    def put_object(self, Bucket, Key, Body, Metadata=None):
        self.objects[Key] = (bytes(Body), dict(Metadata or {}))

    def get_object(self, Bucket, Key):
        body, meta = self.objects[Key]
        return {'Body': io.BytesIO(body), 'Metadata': meta}

    def delete_object(self, Bucket, Key):
        self.objects.pop(Key, None)

    def list_objects_v2(self, Bucket, Prefix, ContinuationToken=None):
        return {'Contents': [{'Key': k} for k in sorted(self.objects) if k.startswith(Prefix)], 'IsTruncated': False}


def bucket() -> S3ArtifactStore:
    store = S3ArtifactStore(endpoint='http://127.0.0.1:1', bucket='b', access_key='a', secret_key='s')
    store.client = MemoryS3()
    return store


def pdf(lines=('Fettuccine Alfredo $12', 'Penne Arrabbiata $10', 'Open Sunday to Thursday 12:00-23:00'), *, pages=1,
        password=None, active=False) -> bytes:
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject, TextStringObject
    writer = PdfWriter()
    font = writer._add_object(DictionaryObject({NameObject('/Type'): NameObject('/Font'),
                                                NameObject('/Subtype'): NameObject('/Type1'),
                                                NameObject('/BaseFont'): NameObject('/Helvetica')}))
    for _ in range(pages):
        page = writer.add_blank_page(width=300, height=400)
        page[NameObject('/Resources')] = DictionaryObject(
            {NameObject('/Font'): DictionaryObject({NameObject('/F1'): font})})
        content = DecodedStreamObject()
        rows = ''.join(f'({t.replace("(", "").replace(")", "")}) Tj 0 -20 Td ' for t in lines)
        content.set_data(f'BT /F1 12 Tf 20 360 Td {rows}ET'.encode('latin-1'))
        page[NameObject('/Contents')] = writer._add_object(content)
    if active:
        script = writer._add_object(DictionaryObject({NameObject('/S'): NameObject('/JavaScript'),
                                                      NameObject('/JS'): TextStringObject('app.alert("run me")')}))
        writer._root_object[NameObject('/OpenAction')] = script
        writer.pages[0][NameObject('/AA')] = DictionaryObject({NameObject('/O'): script})
        writer.add_attachment('payload.exe', b'MZ payload')
    if password:
        writer.encrypt(password)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def video(tmp: Path, *, seconds=1, size='96x64', location=True, data_track=False, name='clip.mp4') -> bytes:
    out = tmp / name
    args = [V.ffmpeg_path(), '-nostdin', '-loglevel', 'error', '-y', '-f', 'lavfi', '-i',
            f'testsrc=size={size}:rate=10:duration={seconds}', '-c:v', 'libx264', '-preset', 'ultrafast',
            '-pix_fmt', 'yuv420p']
    if location:
        args += ['-metadata', 'location=+32.0853+034.7818/']
    if data_track:
        args += ['-timecode', '00:00:00:00']
    subprocess.run([*args, str(out)], check=True, capture_output=True, timeout=120)
    return out.read_bytes()
