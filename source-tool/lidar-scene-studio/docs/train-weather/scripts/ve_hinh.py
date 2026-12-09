import csv,statistics as st,math,sys
import matplotlib; matplotlib.use('Agg')
import matplotlib.pyplot as plt
from scipy import stats
R=sys.argv[1]; O=sys.argv[2]
d={(r['arm'],int(r['seed']),r['set'],r['bin']):r for r in csv.DictReader(open(R+'/ana_per_seed.csv'))}
g=lambda a,s,se,b,m:float(d[(a,s,se,b)][m])
C={'A':'#737373','N':'#f47230','W':'#257de0'}
L={'A':'A: chỉ dữ liệu khô','N':'N: nhiễu ngẫu nhiên (đối chứng)','W':'W: mưa/sương mô phỏng vật lý'}
plt.rcParams.update({'font.size':11,'axes.spines.top':False,'axes.spines.right':False,'axes.edgecolor':'#999','axes.labelcolor':'#191919','xtick.color':'#666','ytick.color':'#666'})
def tci(x):
    return stats.t.ppf(.975,len(x)-1)*st.stdev(x)/math.sqrt(len(x))
# Fig1: real rain + dry, mAP4 per arm, seed dots
fig,axs=plt.subplots(1,2,figsize=(10,4.2))
for ax,(se,title) in zip(axs,[('test_rain_real','Mưa thật (93 cảnh nuScenes)'),('test_real','Trời khô (54 cảnh)')]):
    for i,a in enumerate('ANW'):
        v=[g(a,s,se,'all','mAP4') for s in (1,2,3)]; m=st.mean(v)
        ax.bar(i,m,width=.55,color=C[a],zorder=2)
        ax.errorbar(i,m,yerr=st.stdev(v),color='#191919',capsize=5,lw=1.2,zorder=3)
        ax.scatter([i-.12,i,i+.12],v,s=22,color='white',edgecolor='#191919',lw=1,zorder=4)
        ax.text(i,m+st.stdev(v)+.002,f'{m:.3f}',ha='center',va='bottom',color='#191919',fontsize=11)
    lo=min(g(a,s,se,'all','mAP4') for a in 'ANW' for s in (1,2,3))
    ax.set_ylim(lo-.02,lo+.035); ax.set_xticks(range(3)); ax.set_xticklabels(['A\nchỉ khô','N\nnhiễu ngẫu nhiên','W\nmưa/sương vật lý'])
    ax.set_title(title,loc='left',fontsize=12,color='#191919'); ax.grid(axis='y',color='#e5e5e5',zorder=0); ax.set_ylabel('mAP4')
fig.suptitle('mAP4 trung bình 3 seed (cột), từng seed (chấm), ± độ lệch chuẩn',x=.01,ha='left',fontsize=10,color='#666')
fig.tight_layout(); fig.savefig(O+'/hinh1_mua_that.png',dpi=200); plt.close()
# Fig2: paired gain vs A by range, real rain, per-seed dots
fig,ax=plt.subplots(figsize=(7.5,4.2))
bins=['0-20m','20-30m','30-40m']
for a in 'NW':
    for k,b in enumerate(bins):
        dd=[g(a,s,'test_rain_real',b,'mAP4')-g('A',s,'test_rain_real',b,'mAP4') for s in (1,2,3)]
        x=k+(-.17 if a=='N' else .17); m=st.mean(dd)
        ax.bar(x,m,width=.32,color=C[a],label=L[a] if k==0 else None,zorder=2)
        ax.scatter([x-.07,x,x+.07],dd,s=18,color='white',edgecolor='#191919',lw=1,zorder=4)
        ax.text(x,max(dd)+.0008,f'{m:+.3f}',ha='center',va='bottom',fontsize=10,color='#191919')
ax.axhline(0,color='#191919',lw=.8); ax.set_xticks(range(3)); ax.set_xticklabels(['0–20 m','20–30 m','30–40 m'])
ax.set_ylabel('mAP4 tăng so với A'); ax.grid(axis='y',color='#e5e5e5',zorder=0); ax.legend(frameon=False,loc='upper right',fontsize=10)
ax.set_ylim(-.004,.026)
ax.set_title('Mưa thật: mức tăng so với model chỉ khô, theo khoảng cách',loc='left',fontsize=11.5,color='#191919')
fig.text(.01,.01,'Cột = trung bình 3 seed, chấm = từng seed (so cùng seed). W hơn N ở 20–30 m (p=0.046) và 30–40 m (p=0.035).',fontsize=8.5,color='#666')
fig.tight_layout(rect=(0,.04,1,1)); fig.savefig(O+'/hinh2_khoang_cach.png',dpi=200); plt.close()
# Fig3: paired gain vs A by intensity
fig,axs=plt.subplots(1,2,figsize=(11,4.2))
for ax,(lv,xl,xt) in zip(axs,[([('test_real',0),('test_rain_10',10),('test_rain_syn',25),('test_rain_50',50)],'Mưa (mm/h)',None),
                            ([('test_real',0),('test_fog_150',1),('test_fog_100',2),('test_fog_syn',3),('test_fog_30',4)],'Tầm nhìn sương',['không','150 m','100 m','50 m','30 m'])]):
    ax.axhline(0,color=C['A'],lw=2); 
    for a in 'NW':
        xs=[x for _,x in lv]; vals=[[g(a,s,se,'all','mAP4')-g('A',s,se,'all','mAP4') for s in (1,2,3)] for se,_ in lv]
        m=[st.mean(v) for v in vals]; e=[st.stdev(v) for v in vals]
        ax.fill_between(xs,[p-q for p,q in zip(m,e)],[p+q for p,q in zip(m,e)],color=C[a],alpha=.15,lw=0)
        ax.plot(xs,m,color=C[a],lw=2,marker='o',ms=6,mec='white',mew=1.5,label=L[a])
        ax.text(xs[-1],m[-1]+.0015,f'{m[-1]:+.3f}',ha='center',va='bottom',fontsize=10,color='#191919')
    if xt: ax.set_xticks(range(5)); ax.set_xticklabels(xt)
    ax.set_xlabel(xl); ax.set_ylabel('mAP4 tăng so với A (đường xám = A)'); ax.grid(color='#eee')
axs[0].legend(frameon=False,fontsize=9.5,loc='upper left')
axs[0].set_title('Mưa càng to, khoảng cách W so với A, N càng lớn',loc='left',fontsize=11.5)
axs[1].set_title('Sương càng dày, W càng vượt xa',loc='left',fontsize=11.5)
fig.text(.01,.005,'Trung bình 3 seed, dải mờ = ± độ lệch chuẩn của chênh lệch cùng seed. Chỉ so các model trong cùng một mức thời tiết.',fontsize=8.5,color='#666')
fig.tight_layout(rect=(0,.03,1,1)); fig.savefig(O+'/hinh3_cuong_do.png',dpi=200); plt.close()
print('ok')
