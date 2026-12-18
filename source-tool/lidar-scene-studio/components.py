"""components.py — Thành phần bổ sung, bộ cài không đóng kèm: Blender, asset 3D, kho ảnh mẫu (P1–P2), bộ dữ liệu đầu vào, model và cảnh dựng sẵn của màn "Cảnh 3D".

App quét máy; thiếu thì tải về thư mục dữ liệu, kiểm SHA-256, giải nén.
Chỗ đặt mặc định trùng chỗ desktop.py tìm (<thư mục dữ liệu>/blender, /assets, /p1p2_source), nên không phải ghi cài đặt.
Asset 3D và bộ dữ liệu đầu vào nằm ở Google Drive của nhóm (DRIVE; ai có link đều tải được, gói do desktop/pack_data.py dựng).
Kho ảnh mẫu nằm ở bản phát hành DATA_TAG của repo riêng tư: cần token GitHub như khi cập nhật app.
nuScenes và mọi thứ cắt ra từ nó là CC BY-NC-SA 4.0: chỉ dùng trong nhóm, phi thương mại.
"""
import hashlib
import os
import shutil
import sys
import threading
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

import support
from support import Oops

# Blender chính chủ, bản zip chạy không cần cài (Windows). Máy khác: tự cài từ blender.org.
BLENDER_ZIP = ("https://download.blender.org/release/Blender5.3/blender-5.3.1-windows-x64.zip",
               "7545c1e6e505297e8ba63d2cd6939daeba6c90c91946a8f6b7ef741e334b8005", 425321584)
DATA_TAG = "p1p2-data-v1"
DATA = {   # tên thành phần: [(file, sha256, byte)], giải nén chồng vào cùng một thư mục
    "assets": [("lss-assets-v1.zip", "d1ccb832239dbe99942f1c5f4a1edea07c42dc65aea53b40e5c08deabc16ab5c", 3835257121)],
    "bank": [("p1p2-source-bank.zip", "d1c63741b2629fb9f2bcbdf1784fe7dec4e4f6edbde58d558561676a0a3a8c29", 14217166)],
    "datasets": [("lss-datasets-mini-v1.zip", "cc7be4e6cdeca643d2206f7099d60157a1c67336c5337b10b9f85d67f61913b2", 621435604),
                 ("lss-datasets-trainval06-v1.zip", "5890c8c56c9eae9d5fc4d920b289afb994aee7c49fd313bcc586a57da50dc007", 1365035176)],
    # model nhẹ của màn "Cảnh 3D" (worldmodels.py), 6 gói dưới 7 MB vì connector Drive không nhận file lớn hơn (desktop/pack_data.py worldmodels --part=i/6)
    "worldmodels": [
        ("lss-worldmodels-v1-1.zip", "e8b824da4456123193584f9f29abe92a0d3a24ed54e4ea8498ff3bd4e8deef3a", 6747773),
        ("lss-worldmodels-v1-2.zip", "36d87705e46197bf74c48200a72e3bc16f7071a560e745d0559b063a95ea9a1e", 6113558),
        ("lss-worldmodels-v1-3.zip", "ad55ca3901ca220b1c59d9a1f5d2f23561cd1945f01aa328143e99d8422d4b47", 5204355),
        ("lss-worldmodels-v1-4.zip", "cc3a2dcc64e17b4201bc58d9d55f69bdb954472ad07702758e598f42b4cf1382", 5009591),
        ("lss-worldmodels-v1-5.zip", "a389d52482170f7330379792cb8cc11f110739975a05b55a62ab0410a0b801d5", 4463257),
        ("lss-worldmodels-v1-6.zip", "5acbea0143b0895dab7041c89aa55cd5fea3853b20e376703bfa5606a7f03acc", 4860009),
    ],
}
DRIVE = {   # file nằm ở Google Drive: tên -> id. File không có ở đây thì lấy từ bản phát hành DATA_TAG trên GitHub.
    "lss-assets-v1.zip": "1Rc2M2l8pt9ttYwZVEc_f25kfhnoNhDMo",
    "lss-datasets-mini-v1.zip": "1IGNICxirBabmiHbWHBPWeET1zhbabSaG",
    "lss-datasets-trainval06-v1.zip": "1M6ugbekUTLpNDRe7kKOLVJeORTiJ5Q7W",
    "lss-worldmodels-v1-1.zip": "1z6PozlW85JVMH9nWDLdSO_O-VI4xTVe9",
    "lss-worldmodels-v1-2.zip": "18yZW8oJFe_UWZPQHyAhCJXM5eU3PWrnZ",
    "lss-worldmodels-v1-3.zip": "1QOzdXwAvcYVsvQ_IpkC1AY92Z__fNWuE",
    "lss-worldmodels-v1-4.zip": "1ZMdljkgAP6-JaL0pW3_Qa_Ky5h4VsKFR",
    "lss-worldmodels-v1-5.zip": "1jD_rMResJnOUf4bWAeCBLB5n3Xe90-H2",
    "lss-worldmodels-v1-6.zip": "1F0C4wPMOsoKR9QOEtz76ZUGeyruBzZBt",
}
# Cảnh 3D dựng sẵn (data/worldcache): một zip cắt thành khúc 6,7 MB vì connector Drive không nhận file lớn hơn; install() nối lại rồi giải nén.
# Dựng: desktop/pack_data.py worldcache | split -b 6700000 -a 3 - lss-worldcache-b8.zip.   Mỗi dòng dưới: đuôi khúc, SHA-256, id Drive.
# b8 = worldbake.VERSION của cache trong gói: app chỉ dùng cache đúng VERSION, nên đổi VERSION thì phải đóng gói lại (test_components.py nhắc).
WORLDCACHE, WORLDCACHE_SCENES = "lss-worldcache-b8.zip", 11   # 10 cảnh của nusc_plus và scene-0061 của nusc
_WC = [l.split() for l in """
aaa d49d192c4692334480c769e0f5772d1be93f7915b7f16d2c0002230acb8b7cc5 1ZjbOkQ1QK_wg9tBpCQ_MuL4auHwnzok_
aab 670507517f6cf428aa1f927d3058339e5467df153be0078b136663cfa8a59f29 1NoNI8kz7-FiSjIys5VsmiR55v15jw2er
aac 87e4b60f9d03558e7c30dc4c6345081964c903f75e25c6fbe1e38d6aa1709efe 1cx17xXHd_uMjyolgUiumemAW-rq3LzGL
aad 47d6dda4a435f88519048a1c1b4b15fc8e2fcbec2e81bced1e3f41d618aae26b 1MDYMlkAj_e1WL9tq33jcTBU2_1fTyx77
aae 857030eb5752572e6ebf1ed8c83f10a37892b815941fc9b39e944f321cb1b950 1mGxqiGImkpIVwiqQ-d6ZsRCkCerXLJwD
aaf a07c7b4aa5730ecbcdc130780a73dbc7d59df4b62f635f43cebc158ae289857f 10l8jre5IenvxkqZjss8GUFXRN_zsKfhQ
aag a9d5d596e4814fd787debeaac1f921a6f2869924ff776e9991cda011507b6b1c 1JS3TE0tEvhuHwxExQyNUulrNe2NEhh2K
aah f3b9ffc97fd653bc335788050f645ae95cab9b6c08337bb3d2616baaa146a428 1sxo9pRjO6ZvJISZmGjenWWSKA6-Aqwpr
aai 6c03bd65b98f0af55e0d0e324bc9708cac2b466e4d9a9e4602029b8aa5a83fa4 1Hq9mHTB5BMu0HgWKSAjW29MBhB4QWFPJ
aaj 8302f08728ab6183886eea54d1d9744529251589fe3cc1486ae44a7ffaf4f32d 10qi6Zs4GwITzMorwIfxAdJHBvcBvhT6Z
aak 7ce19c831946f5563dbd22102a6409eb5fc959b40dd3db530a441e56ac700ab9 1uCRgfjQIkXnW0qFAjutYBw09NptQ9sHC
aal bbe88b266a9c8c6889ac8ef6b3fcd1d006ab5839c93c7725aa8ec5a0560235f4 1bHawFkLPCv50uYrUDJQVnnZGATbZTBZG
aam 5813f0b0ea0aab742740b5310575a76d52494e4a72c4c551cf26e28fc676fe82 1zG0F7Bu6RCV00QJ2gQaCAFWfxaTpAxLp
aan 1b4213857fe027fc8e4f014095b8a42db32cbccb8e1a4f8fcf1be4adf695dcf0 1vxlFWShw8rUGZQwU-GSXcgOAFrgvXUve
aao 1ee0bd5b30bb1bdaf509d43da31bd0156d6ba0f62b5e530811055567800560c6 1a2pAUEXyy--T_IZ9yHfTiKURMirOpeu-
aap 81a5dc827c7a687c4a16c16c0bcf854142a1b4f446c0993f4f62460eed3fc97c 1kwoNbK3_3xE_Kt1ABQszIb1VhFk15iWl
aaq 01d33b173d29b877d11cd63c67189c82475d61a397e1001f73582ee2bd187611 1HV0Cmv3eZ2_HabxIeUNGENka3RBxqwNM
aar cb7657580ed1f2d84b3a30065b41c002b0c802ec3099596ac09322e288617654 1oGmV5b1XyxW_4x3A42TCXdMmhVtaFRg_
aas 998f0ea723c4bd18f293fcb14ec35076fb09ca27f61f1b52f5b895863581ce56 1sTbAOdV5QazzFfx5iwViDRAvef3tjK7i
aat 13eafc0ff6bb2bb1a963525bb0e6996cc9a919f5b117de9d8cb550b38e4c0fae 1B2dxiuZQKKKMmLQmqBfCzlsnpnQPdJyX
aau fe204afb68ae2dcaa1778330429dec30bc3ed34ee7a4d33c26b0a25fc39fc8f0 11h0TsHmKFJ8Hrh4eK3hqRBD2kXk3RxyP
aav e58020c03a9d018dd442bf88069f47254cd4d8e5b8e4283d277288f7b830b4ac 1TF31xsZDfK6-NAcrUFyn6uyWRtAEW0T3
aaw 4298ea6797c849f6e807ce3d966427f4684d3630d40197842dbdead7c10526e0 1KzOrOWXgRyhK4VAj_LGbIWa9pMgdQh40
aax 7cbd420c7c5ae403eed3f299c1e3819eaec6cd1cc995fd4456cf9fbfddc83256 1kSV_eBNBw7TDmSZ8Bv-b8vLdJ0oXKoNy
aay 82fc9856eefd9bb123385444410a72872ca48b969a73bf4762a71e583e9f0f6d 1fj7Qnq188g3x048UOJwtMZlgdXj54SR6
aaz df775c98dc46de83535bed7c5c1b2f44131586f26327113ddee1b59bd30c5908 1iF5q0WqAorfFkJrBP0eFN6joN2LhuSzQ
aba 5aaf3dfc7f0ecd66a1649abfedd06ee97fa2e421d60c2e761a91cc99280b5046 1dyOCOtGwn9XYlc-xpVh5GKxS3wT3gGzL
abb 5489b2941530df71631460a495f81b4ef4b699b7a9f1783ba34c7faa8970743a 1LpA_XVpCzchT59izidDVJC9t4DQ0mqt8
abc d7f29487a47ee2dbd7fda13f9c93fd30b99dc195b76be73a3bf6c8511a5ff954 1U2t-3UOyqHMe0Hkf5oEFisi2mfqfw0H-
abd c4ef069cf7bdc3f67d1ede3513735532aeb02717bcd4aca2f090b0495902e5b5 1fIZSvdppcdFpKfYjcvN5k85TVprp4C-e
abe 459dfcc758b0750ee8528d3a4c16bad513ed6d31b71a6130affe79d928cde8ea 12rzmr_yFpwymuCUcjL21D3GFefyVcztA
abf 54a18f8647e44d2c31d36c23ae5e4e285ce76504d835709766ff9a53aa63b682 1uYH__8d-vbFCdw4fau03XVHhI_uPpVCX
abg d13d166d3d77ba8ff31abff41befd58192f02013b92b4e977889aa4a3ebacaf7 1E-MPGEf3hPTXMIo7oJgjeGVmiTHBU6C0
abh 72ba5c2c11bd22729ab22bf50416bd2e085178ad9ab5320402dfffccf348ec93 1NBTZ_xM9OIPm6s7TVaMqpeB06t2EH3R0
abi 738793b2ceceb4c3700b333d5d5f64f241855ed047144e3140f41e82083f44d9 1b7GqljLR5II64QBNzFa60JuDnnElu8_G
abj 89d476ad195c9d75cb44ca09ef49f342a071ef5be2a57abcb977efd86eaec526 1GLivXWGPCDOvKyI9qprTFWwmy1U6sr8g
abk 37c2fb70b2e344b24d2ffc90f137856da229eaf0333a13e96ad324dc98ecf3af 1sjnWee605NB4QcIoYLhwcpZ2wa9WMPS7
abl 2b94f357818cdc7249acaf84236f2fdfc6b945032f360395f4de9464ef049d23 1Zr2B0_0EGHwRsRD0r4uVSPUfTmlWR7Rf
abm 9ea278364378df025e88f2f4279289bbca36011a8506510f9a8f16733597e3f1 1bLPFBRMzBZejlzPbHnE2vVVKkbI5XDxP
abn b528a1fe1178a63262369802c6ff9144090332be25da4d34abc850e5de2a727d 1PDVy4eOBw_0Vuqe9clIZ1Z1clYaQjlmH
abo 787c926b1b893ada908336e027a3117def5d212bf4c589e93840ef8764d74195 17qCViNQufEivpsgUx9xVWomjc4k02hhm
abp 39b6f1484632a00db0afcc10e66e057bd57f39256e19f5e9d2c39d7d5e330853 1euCStqNy_JhYN4zHebUQGgnW5ZGjZQDi
abq 0a72e8363cb1bec83a519b9ad406f523c71f6de7e0e5f1f89a51e71b675ab8e0 1sKtSwgjDZGtSo0HdeXxb5FeIwybHt6eO
abr d6b2d6e73ff1078f88f595894dc5e2f3ffe731d6354d9c214f973e070ef89072 1v0W-F4zELX9TiZt_9dzFiVZghXQMxHgk
abs ee2741c3382acca1347e4ee9de56d34725f041ff6782586b8e6bf3781c992e53 1qu8l2aBqbGaHF2BwWLQg1VY-lQTYCtP3
abt 4e1ef07705313b8800dc9c1bb3a164907cadb147f3d2b4b72a5d519cb38fc477 1MJbg2BllRBaUiV78WsZ5EDR0MAm2t-lr
abu 95f47497bd578401216dab611395357af747805b30f570db6101a09aacaa2cca 1GL-NxQ6FfQYxHuK1IvG5z-axOIRSm_8D
abv edb6b909afd72b27b1c5ddd4bc827faef69c1041decca45eb437c193fa431a5a 16U7y0uVsY-eqafuaaHMX1hpasZjbnnm7
abw 5729c0ec178d9d232a9fab55d46a7044262d1827c4863572dd8b97aed768adbe 1_uDoEFxOCiCGufvWAm6XDf962OLk_M4B
abx b23284587d43a739e8f19e19845eb94faba7dd3a0e26063047e8c82a000e417e 1ydO8Fo2nTU3MgaQt0Br48f-jVL3GFmj5
aby d17597940bb8ce9d406b07a0a012f84ff72066bfaae6ab1021b5e88c1db085f6 17IQMGN_D3m8B9EKc0GAIuMll0Rh3vOos
abz c19db840ea94f42e7c7151c83a4a7a255a1795b79ba2c739b97c8e8257c1f3c3 1jINXG6XhqzOz0MFk3VLGIzl3px5p_a4p
aca d4f0087c076e04d8c74213eeef780e03851f8b2abafe583fc3db6e99dd814208 1SMLXEgUOlE6oI9rkaZETMBbQhgYOyosJ
acb 65096aa3daf58613ffaaebe13a841a1f6eddee513376bc9c0e6df3f9b1735a4b 1l5VttTwB6Sts1dVIq667IiqnUftF0BvV
acc 5b4d0a83f601dbbd401893bcd1ab069ec8e51bc8eebd632227798c7277c97f43 1zdwHxKD9tkaSNaWrTeTriUIUQqsg4-cj
acd 762eed86bd15eea26ed24582a42ee38ee6fd2acc6208a3b09af4d30648487458 1OdGY7nwBxxu7C25MaGi1La4zBEuZjMZ1
ace ec23d5a8ffd1e18bc36606cf94f6de56dee7d9acaa9228119e4ec389e65fe554 1ilbhI5STZAlBcOQEPflgHytLRSiefUIB
""".split("\n") if l]
DATA["worldcache"] = [(f"{WORLDCACHE}.{s}", sha, 3878691 if s == _WC[-1][0] else 6700000) for s, sha, _ in _WC]
DRIVE.update({f"{WORLDCACHE}.{s}": d for s, _, d in _WC})
DATASETS_MARK = "sources/.lss-datasets-v1"   # ghi sau khi giải nén xong gói bộ dữ liệu
SETS = ("nusc", "nusc_plus", "nusc_tv06", "nusc_tv06_extra", "nusc_tv06_map", "rare_test", "rare_train")   # các bộ trong hai gói (desktop/pack_data.py SETS)
UA = {"User-Agent": "LiDAR-Scene-Studio"}
JOBS = {}   # tên -> {busy, done, total, stage, stage_en, error, error_en, ok}


def blender_exe(setting: str, home: Path) -> Path | None:
    """Blender cho P1–P2: file hay thư mục trong Cài đặt; để trống thì tìm bản đã tải, PATH, chỗ cài mặc định."""
    if setting:
        tries = [Path(setting)]
    else:
        which = shutil.which("blender")
        tries = sorted((home / "blender").glob("blender-*"), reverse=True) + ([Path(which)] if which else []) + sorted(
            Path(os.environ.get("ProgramFiles", "C:/Program Files")).glob("Blender Foundation/Blender*"), reverse=True) + [Path("/Applications/Blender.app")]
    for p in tries:
        for f in (p, p / "blender.exe", p / "blender", p / "Contents/MacOS/Blender"):
            if f.is_file():
                return f
    return None


def assets_dir(setting: str, home: Path) -> Path:
    return Path(setting or os.environ.get("P1P2_ASSETS") or home / "assets")


def scan(settings: dict, home: Path) -> dict:
    """Máy đang có gì; giao diện hiện kèm tiến độ tải (JOBS)."""
    b = blender_exe(settings.get("blender", ""), home)
    a = assets_dir(settings.get("assets", ""), home)
    have = [n for n in SETS if (home / "data" / f"{n}.json").is_file()]   # bộ đã có trên máy dù không tải qua app (thêm tay, máy cũ)
    return {"blender": {"ok": bool(b), "path": str(b or ""), "size": BLENDER_ZIP[2], "auto": sys.platform == "win32"},
            "assets": {"ok": (a / "truck").is_dir(), "path": str(a), "size": sum(s for *_, s in DATA["assets"]), "auto": True},
            "bank": {"ok": (home / "p1p2_source" / "generation.json").is_file(), "path": str(home / "p1p2_source"),
                     "size": sum(s for *_, s in DATA["bank"]), "auto": True},
            "datasets": {"ok": (home / "data" / DATASETS_MARK).is_file() or len(have) == len(SETS), "path": str(home / "data"),
                         "size": sum(s for *_, s in DATA["datasets"]), "auto": True, "have": have, "of": len(SETS)},
            "worldmodels": {"ok": (home / "data" / "worldmodels" / "index.json").is_file(), "path": str(home / "data" / "worldmodels"),
                            "size": sum(s for *_, s in DATA["worldmodels"]), "auto": True},
            "worldcache": {"ok": len(list((home / "data" / "worldcache").glob("*/*/meta.json"))) >= WORLDCACHE_SCENES, "path": str(home / "data" / "worldcache"),
                           "size": sum(s for *_, s in DATA["worldcache"]), "auto": True},
            "token": bool(settings.get("gh_token")), "jobs": JOBS}


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def _fetch(r, dest: Path, sha: str, job: dict):
    """Ghi luồng tải vào dest, cộng tiến độ, kiểm SHA-256; sai thì xoá file."""
    h, part = hashlib.sha256(), dest.with_suffix(".part")
    with r, part.open("wb") as f:
        while chunk := r.read(1 << 20):
            f.write(chunk)
            h.update(chunk)
            job["done"] += len(chunk)
    if h.hexdigest() != sha:
        part.unlink()
        raise Oops(f"File {dest.name} tải về bị hỏng (sai mã kiểm tra). Bấm tải lại.", f"{dest.name} is corrupt (SHA-256 mismatch).")
    part.replace(dest)


def _release_assets(token: str) -> dict:
    import json
    with support.github(f"/repos/{support.REPO}/releases/tags/{DATA_TAG}", token) as r:
        return {a["name"]: a["id"] for a in json.loads(r.read()).get("assets", [])}


def _drive(fname: str):
    """Mở luồng tải một file Google Drive chia sẻ theo link. Drive trả trang HTML khi file bị khoá hoặc hết hạn mức tải."""
    link = f"https://drive.google.com/file/d/{DRIVE[fname]}/view"
    try:
        r = urllib.request.urlopen(urllib.request.Request(f"https://drive.usercontent.google.com/download?id={DRIVE[fname]}&export=download&confirm=t", headers=UA), timeout=60)
    except urllib.error.HTTPError as e:
        r = e
    if getattr(r, "code", 200) != 200 or "text/html" in r.headers.get("Content-Type", ""):
        raise Oops(f"Google Drive không cho tải tự động {fname} (file bị khoá hoặc hết hạn mức tải trong ngày). Tải bằng trình duyệt ở {link}, "
                   "chép file vào thư mục downloads trong thư mục dữ liệu, rồi bấm tải lại.",
                   f"Google Drive refused the automatic download of {fname} (not shared, or over its daily quota). Download it in a browser from {link}, "
                   "put the file in the downloads folder inside the data folder, then start the download again.")
    return r


def _unpack_datasets(z: zipfile.ZipFile, data: Path) -> list[str]:
    """Giải nén một gói bộ dữ liệu vào thư mục data: file nguồn vào sources/, json ở gốc với @SRC@ đổi thành đường dẫn thật.
    Bộ dữ liệu trùng tên đã có trên máy thì giữ nguyên (không ghi đè dữ liệu của người dùng); trả tên các bộ đó."""
    src, kept = (data / "sources").resolve().as_posix().encode("utf-8"), []
    for m in z.infolist():
        if m.is_dir():
            continue
        dest = data / m.filename
        if "/" in m.filename:
            if not (dest.is_file() and dest.stat().st_size == m.file_size):
                z.extract(m, data)
        elif dest.exists():
            kept.append(m.filename)
        else:
            dest.write_bytes(z.read(m).replace(b"@SRC@", src))
    return kept


def install(name: str, token: str, home: Path) -> dict:
    """Tải và giải nén một thành phần ở luồng nền; giao diện hỏi lại scan() để lấy tiến độ."""
    if name not in ("blender", *DATA):
        raise KeyError(name)
    job = JOBS.get(name)
    if job and job["busy"]:
        return job
    files = [(Path(BLENDER_ZIP[0]).name, BLENDER_ZIP[1], BLENDER_ZIP[2])] if name == "blender" else DATA[name]
    github = name != "blender" and any(f not in DRIVE for f, *_ in files)
    if github and not token:
        raise Oops("Cần token GitHub (quyền đọc repo của nhóm) để tải. Dán token ở Cài đặt > Cập nhật.",
                   "A GitHub token (read access to the team repo) is needed. Paste it in Settings > Updates.")
    if name == "blender" and sys.platform != "win32":
        raise Oops("Trên máy này hãy tự cài Blender từ blender.org.", "Install Blender from blender.org on this computer.")
    total = sum(s for *_, s in files)
    home.mkdir(parents=True, exist_ok=True)
    free, need = shutil.disk_usage(home).free, int(total * 2.4)   # file zip cộng phần giải nén
    if free < need:
        raise Oops(f"Ổ đĩa chứa {home} còn {free / 1e9:.1f} GB trống; cần khoảng {need / 1e9:.1f} GB để tải và giải nén.",
                   f"The disk holding {home} has {free / 1e9:.1f} GB free; about {need / 1e9:.1f} GB is needed to download and unpack.")
    job = JOBS[name] = {"busy": True, "done": 0, "total": total, "stage": "Đang tải", "stage_en": "Downloading",
                        "error": "", "error_en": "", "ok": False, "kept": []}
    target = {"blender": home / "blender", "assets": home / "assets", "bank": home / "p1p2_source", "datasets": home / "data",
              "worldmodels": home / "data" / "worldmodels", "worldcache": home / "data" / "worldcache"}[name]

    def work():
        down = home / "downloads"
        try:
            down.mkdir(parents=True, exist_ok=True)
            ids = _release_assets(token) if github else {}
            for fname, sha, size in files:
                dest = down / fname
                if dest.is_file() and dest.stat().st_size == size and _sha(dest) == sha:
                    job["done"] += size   # đã tải đủ ở lần trước (lỗi lúc giải nén)
                    continue
                if name == "blender":
                    r = urllib.request.urlopen(urllib.request.Request(BLENDER_ZIP[0], headers=UA), timeout=60)
                elif fname in DRIVE:
                    r = _drive(fname)
                else:
                    if fname not in ids:
                        raise Oops(f"Bản phát hành {DATA_TAG} thiếu file {fname}.", f"Release {DATA_TAG} has no {fname}.")
                    r = support.github(f"/repos/{support.REPO}/releases/assets/{ids[fname]}", token, "application/octet-stream", 60)
                    if getattr(r, "code", 200) in (301, 302, 303, 307, 308):
                        r = urllib.request.urlopen(urllib.request.Request(r.headers["Location"], headers=UA), timeout=60)
                _fetch(r, dest, sha, job)
            job.update(stage="Đang giải nén", stage_en="Extracting")
            target.mkdir(parents=True, exist_ok=True)
            if name == "worldcache":   # nối các khúc thành một zip, xoá khúc ngay khi nối để không tốn gấp ba chỗ
                whole = down / WORLDCACHE
                try:
                    with whole.open("wb") as o:
                        for fname, *_ in files:
                            o.write((down / fname).read_bytes())
                            (down / fname).unlink()
                    with zipfile.ZipFile(whole) as z:
                        z.extractall(target)
                finally:
                    whole.unlink(missing_ok=True)
            for fname, *_ in [] if name == "worldcache" else files:
                with zipfile.ZipFile(down / fname) as z:
                    if name == "datasets":
                        job["kept"] += _unpack_datasets(z, target)
                    else:
                        z.extractall(target)
                (down / fname).unlink()
            if name == "datasets":
                (target / DATASETS_MARK).write_text("ok")
            job["ok"] = True
        except Oops as e:
            job.update(error=str(e), error_en=e.en)
            support.log_error("server", f"components.{name}", e.en, level="user")
        except Exception as e:
            job.update(error=f"Tải {name} bị lỗi: {e}", error_en=f"{name} install failed: {type(e).__name__}: {e}")
            support.log_exception("server", f"components.{name}", e)
        finally:
            job.update(busy=False, stage="", stage_en="")
    threading.Thread(target=work, daemon=True).start()
    return job
