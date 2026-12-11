"""Fail-closed mask allowlist: no automatic regeneration or deletion of source data."""
import hashlib, json, os
from pathlib import Path
from p2_classes import PHOTO_CLASSES

APPROVAL_FILE = Path(__file__).resolve().with_name('approved_masks.json')
# bản cài đặt kho ảnh mẫu ở thư mục dữ liệu người dùng (desktop.py đặt P1P2_SOURCE_BANK)
SOURCE_BANK = Path(os.environ.get('P1P2_SOURCE_BANK') or APPROVAL_FILE.parent / 'source_bank')

def file_sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def candidates(project, bank):
    folders=[]
    for name in ('camera_donor_bank_step4','camera_donor_bank_step4b'):
        root=Path(project)/'outputs'/name
        if root.is_dir(): folders.extend(sorted(x for x in root.iterdir() if x.is_dir()))
    if bank and Path(bank).is_dir(): folders.append(Path(bank))
    seen=set()
    for folder in folders:
        for p in sorted(folder.glob('donor_*/report.json')):
            if p in seen:continue
            seen.add(p)
            try:
                r=json.loads(p.read_text(encoding='utf-8-sig'))
                mask=p.parent/'recommended'/'mask_full.png'
                if r.get('qc_status')!='REVIEW_REQUIRED' or not r.get('recommended_method') or not mask.is_file():continue
                if r.get('class',r.get('source_box',{}).get('label')) not in PHOTO_CLASSES:continue
                key=(r['donor_id'],r['camera'],r['source_image_sha256'],file_sha(mask))
                yield p.parent,r,key
            except (OSError,ValueError,KeyError,TypeError):continue

def approved(path=None):
    # path=None: đọc APPROVAL_FILE lúc gọi, để test trỏ sang file tạm mà không ghi đè danh sách duyệt thật
    path=path or APPROVAL_FILE
    if not Path(path).is_file():return set()
    doc=json.loads(Path(path).read_text(encoding='utf-8-sig'))
    if doc.get('schema')!='p2-human-reviewed-masks-v1':raise ValueError('Invalid mask approval manifest')
    return {(x['donor_id'],x['camera'],x['source_image_sha256'],x['mask_file_sha256']) for x in doc['approved']}

def allowed_bank(project,bank,path=None):
    keys=approved(path)
    return {(k[0],k[1]):(folder,r) for folder,r,k in candidates(project,bank) if k in keys}


OFFLINE_BANK_SCHEMA = 'p2-offline-source-qc-v1'


def offline_bank(project, quarantine):
    # Every folder with a generation.json (root, multiview, classes, one per dataset...).
    return {k: v for index in sorted(SOURCE_BANK.rglob('generation.json'))
            for k, v in read_offline_bank(index.parent, quarantine).items()}


def read_offline_bank(root, quarantine):
    index = root / 'generation.json'
    if not index.is_file():
        return {}
    inventory = json.loads(index.read_text(encoding='utf-8'))
    if inventory.get('schema') != OFFLINE_BANK_SCHEMA:
        raise ValueError('Invalid offline source bank inventory')
    keys = {(r['donor_id'], r['camera']) for r in inventory['views']}
    rejected = root / 'quarantined.json'
    if rejected.is_file():
        excluded = json.loads(rejected.read_text(encoding='utf-8'))
        keys -= {(r['donor_id'], r['camera']) for r in excluded}
    result = {}
    for donor, camera in sorted(keys):
        if donor in quarantine:
            continue
        folder = root / ('donor_' + hashlib.sha256((donor + '|' + camera).encode()).hexdigest()[:20])
        record = json.loads((folder / 'report.json').read_text(encoding='utf-8'))
        mask = folder / 'recommended' / 'mask_full.png'
        if (record.get('schema') == OFFLINE_BANK_SCHEMA
                and record.get('qc_status') == 'OFFLINE_QC_REVIEW_ONLY'
                and record.get('training_ready') is False
                and record.get('nuscenes_visibility_token') == '4'
                and (record.get('donor_id'), record.get('camera')) == (donor, camera)
                and record.get('class') in PHOTO_CLASSES
                and record.get('source_box',{}).get('label') == record.get('class')
                and record.get('mask_file_sha256') == file_sha(mask)):
            result[(donor, camera)] = (folder, record)
    return result
