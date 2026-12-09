"""Create a local visual review of existing donor masks; no model or deletion."""
import argparse, base64, html, io, json
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
from strict_masks import candidates, file_sha, APPROVAL_FILE
from p2_render import QUARANTINED_DONORS

def dataurl(im):
    out=io.BytesIO();im.save(out,format='PNG');return 'data:image/png;base64,'+base64.b64encode(out.getvalue()).decode('ascii')

def make(project,bank,out):
    rows=[];items=[];errors=[];seen=set();tiles=[]
    for folder,r,k in candidates(project,bank):
        if k in seen:continue
        seen.add(k)
        if k[0] in QUARANTINED_DONORS:continue
        try:
            path=Path(r['image_path'])
            if file_sha(path)!=k[2]:raise ValueError('Source RGB hash mismatch')
            with Image.open(path) as im:source=im.convert('RGB')
            with Image.open(folder/'recommended'/'mask_full.png') as im:mask=im.convert('L').point(lambda x:255 if x>127 else 0)
            if source.size!=mask.size:raise ValueError('Mask size mismatch')
            x,y,X,Y=map(int,r['roi_xyxy']);w,h=source.size;pad=round(.18*max(X-x,Y-y));roi=(max(0,x-pad),max(0,y-pad),min(w,X+pad),min(h,Y+pad))
            if roi[2]<=roi[0] or roi[3]<=roi[1]:raise ValueError('Invalid ROI')
            sc=source.crop(roi);mc=mask.crop(roi);fg=Image.new('RGB',sc.size,(200,200,200));fg.paste(sc,mask=mc)
            sc.thumbnail((640,360));fg.thumbnail((640,360))
            tile=Image.new('RGB',(1040,320),(236,239,242));draw=ImageDraw.Draw(tile)
            try:font=ImageFont.truetype('DejaVuSans.ttf',17)
            except OSError:font=ImageFont.load_default()
            draw.text((12,9),k[0]+' | '+k[1],fill=(20,30,40),font=font)
            for j,im in enumerate((sc,fg)):
                im=im.copy();im.thumbnail((500,245));x0=10+j*520+(500-im.width)//2;y0=65+(245-im.height)//2
                draw.text((10+j*520,40),('Source RGB','Mask cutout')[j],fill=(20,30,40),font=font);tile.paste(im,(x0,y0))
            tiles.append(tile)
            i=len(items);items.append(dict(zip(('donor_id','camera','source_image_sha256','mask_file_sha256'),k)))
            rows.append(f'<section><h3>{html.escape(k[0])} · {html.escape(k[1])}</h3><div class="imgs"><figure><figcaption>RGB goc</figcaption><img src="{dataurl(sc)}"></figure><figure><figcaption>Mask ghep tren nen xam</figcaption><img src="{dataurl(fg)}"></figure></div><label><input type="checkbox" data-i="{i}"> Giu mask nay: day du than, banh xe nhin thay, khong dinh nen, khong bi che khuat nguon</label></section>')
        except (OSError,ValueError,KeyError,TypeError) as e:errors.append(k[0]+' '+k[1]+': '+str(e))
    # JSON fields only; no external script or network calls.
    payload=json.dumps(items,ensure_ascii=True).replace('<','\\u003c')
    page='''<!doctype html><html lang="vi"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Donor mask review</title><style>body{max-width:1150px;margin:auto;background:#17212a;color:#edf2f6;font:16px system-ui;padding:24px}section{border:1px solid #46515a;border-radius:8px;padding:16px;margin:18px 0}.imgs{display:flex;flex-wrap:wrap;gap:12px}figure{margin:0;flex:1;min-width:260px}img{max-width:100%;height:auto;image-rendering:auto}button{padding:12px;cursor:pointer}label{display:block;margin:12px 0}</style><h1>Kiểm duyệt mask nguồn P2</h1><p>Mặc định tất cả bị loại. Chỉ chọn ảnh xe đầy đủ, không nền thừa và không che khuất từ nguồn. Mask nguồn tốt không bảo đảm vị trí đích không lơ lửng.</p><button id="save">Tải approved_masks.json</button><p>Lưu file vào cùng thư mục p1p2.py, thay file rỗng, sau đó khởi động lại tool. Không duyệt nếu còn nghi ngờ.</p>'''+''.join(rows)+'<h2>Không thể kiểm tra</h2><pre>'+html.escape('\n'.join(errors) or 'None')+'</pre><script>const items='+payload+''';document.getElementById('save').onclick=()=>{const approved=[...document.querySelectorAll('input:checked')].map(e=>items[Number(e.dataset.i)]);const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([JSON.stringify({schema:'p2-human-reviewed-masks-v1',approved},null,2)],{type:'application/json'}));a.download='approved_masks.json';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000)};</script></html>'''
    out.write_text(page,encoding='utf-8')
    for start in range(0,len(tiles),6):
        batch=tiles[start:start+6];sheet=Image.new('RGB',(1040,320*len(batch)),(236,239,242))
        for i,tile in enumerate(batch):sheet.paste(tile,(0,320*i))
        sheet.save(out.with_name(f'mask_review_{start//6+1:02d}.jpg'),quality=94)
    return len(items),errors

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--project',type=Path,required=True);p.add_argument('--bank-dir',type=Path,required=True);a=p.parse_args();out=APPROVAL_FILE.with_name('mask_review.html');n,errors=make(a.project,a.bank_dir,out);print('Reviewable masks:',n,'Unreviewable:',len(errors));print('Open:',out)
