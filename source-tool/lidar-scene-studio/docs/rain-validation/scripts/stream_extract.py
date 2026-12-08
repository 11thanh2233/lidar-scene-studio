"""Đọc tar.gz từ stdin, chỉ giải nén các file có tên trong danh sách. python stream_extract.py <wanted.txt> <dst>"""
import os, sys, tarfile
wanted = set(open(sys.argv[1]).read().split()); dst = sys.argv[2]; n = 0
with tarfile.open(fileobj=sys.stdin.buffer, mode="r|gz") as tar:
    for m in tar:
        name = m.name[2:] if m.name.startswith("./") else m.name
        if m.isfile() and name in wanted:
            f = tar.extractfile(m); p = os.path.join(dst, name)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            open(p, "wb").write(f.read()); n += 1
print(n, "file đã giải nén /", len(wanted), "cần")
